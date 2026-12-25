import Foundation
import Network

/// A real HTTP server on a loopback port that plays an `eta-api` whose state a test changes.
final class ScriptedServer: @unchecked Sendable {
    struct Work {
        var run: String
        var status = "running"
        var workflow: String?
        var key: String?
        var endReason: String?
        var inForecasts = true
        /// Seconds from now.
        var finish: Double? = 200
    }

    private let lock = NSRecursiveLock()
    private let queue = DispatchQueue(label: "scripted")
    private var listener: NWListener?
    private var streams: [NWConnection] = []
    private var tasks: [String: Work] = [:]
    private var seen: [String] = []
    private var heartbeat: DispatchSourceTimer?

    /// Added to every time the server gives.
    var clockAhead: Double = 0
    /// Seconds to hold back the answer to the n-th list of tasks; what it says is fixed before.
    var listDelays: [Double] = []
    /// Status code for everything but the stream.
    var failing: Int?
    /// Accept a stream but say nothing.
    var mute = false
    private(set) var port: UInt16 = 0

    var url: URL { URL(string: "http://127.0.0.1:\(port)")! }

    init(_ tasks: [String: Work] = [:]) async throws {
        self.tasks = tasks
        try await start()
    }

    func start() async throws {
        let parameters = NWParameters.tcp
        parameters.allowLocalEndpointReuse = true
        parameters.requiredLocalEndpoint = .hostPort(
            host: "127.0.0.1", port: port == 0 ? .any : NWEndpoint.Port(rawValue: port)!)
        let listener = try NWListener(using: parameters)
        listener.newConnectionHandler = { [weak self] in self?.accept($0) }
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            listener.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    listener.stateUpdateHandler = nil
                    done.resume()
                case .failed(let error):
                    listener.stateUpdateHandler = nil
                    done.resume(throwing: error)
                default: break
                }
            }
            listener.start(queue: queue)
        }
        lock.withLock {
            self.listener = listener
            port = listener.port!.rawValue
        }
    }

    func stop() {
        lock.withLock {
            listener?.cancel()
            streams.forEach { $0.cancel() }
            streams = []
            heartbeat?.cancel()
        }
    }

    // MARK: what a test does

    func dropStreams() {
        lock.withLock {
            streams.forEach { $0.cancel() }
            streams = []
        }
    }

    func set(_ id: String, _ work: Work?, tell: Bool = true) {
        lock.withLock { tasks[id] = work }
        if tell { change() }
    }

    func change(_ id: String, _ edit: (inout Work) -> Void) {
        lock.withLock { edit(&tasks[id]!) }
        change()
    }

    func change() { push("change", ["seq": 2, "as_of": time(0), "tasks": [], "runs": []]) }

    func beat(every seconds: Double) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + seconds, repeating: seconds)
        timer.setEventHandler { [weak self] in
            guard let self else { return }
            push("heartbeat", ["as_of": time(0)])
        }
        timer.resume()
        lock.withLock { heartbeat = timer }
    }

    /// Requests so far whose method and path begin with this.
    func count(_ prefix: String) -> Int { lock.withLock { seen.count { $0.hasPrefix(prefix) } } }
    var requests: [String] { lock.withLock { seen } }

    // MARK: answers

    private func push(_ event: String, _ data: [String: Any]) {
        let text = "id: 1\nevent: \(event)\ndata: \(String(decoding: json(data), as: UTF8.self))\n\n"
        lock.withLock { streams }.forEach { $0.send(content: Data(text.utf8), completion: .idempotent) }
    }

    private func json(_ value: Any) -> Data { try! JSONSerialization.data(withJSONObject: value) }

    private func time(_ seconds: Double) -> String {
        Date(timeIntervalSinceNow: seconds + clockAhead)
            .formatted(Date.ISO8601FormatStyle(includingFractionalSeconds: true))
    }

    private func finish(_ work: Work) -> [String: Any] {
        func quantile(_ share: Double) -> Any { work.finish.map { time($0 * share) as Any } ?? NSNull() }
        return ["p20": quantile(0.8), "p50": quantile(1), "p80": quantile(1.2)]
    }

    private func listed(_ id: String, _ work: Work) -> [String: Any] {
        [
            "task_id": id, "run_id": work.run, "workflow_id": work.workflow as Any? ?? NSNull(),
            "status": work.status, "task_key": work.key as Any? ?? NSNull(), "waiting_for": [Any](),
            "first_started_at": time(-60), "last_event_at": time(-60), "active_seconds": 0,
            "active_since": time(-60), "end_reason": work.endReason as Any? ?? NSNull(),
            "workflow_name": work.workflow as Any? ?? NSNull(),
        ]
    }

    private func answer(_ method: String, _ target: String, _ body: Data) -> (Int, Data, Double) {
        let path = String(target.split(separator: "?")[0])
        if let failing { return (failing, json(["detail": "no"]), 0) }
        let isOpen = { (w: Work) in
            !["completed", "failed", "cancelled"].contains(w.status) && w.endReason == nil
        }
        if path == "/v1/tasks" {
            let open = tasks.filter { isOpen($0.value) }.map { listed($0.key, $0.value) }
            let delay = listDelays.isEmpty ? 0 : listDelays.removeFirst()
            return (200, json(["items": open, "as_of": time(0)]), delay)
        }
        if path == "/v1/tasks/forecasts" {
            let ids = (try? JSONSerialization.jsonObject(with: body) as? [String: Any])?["task_ids"]
            var found: [String: Any] = [:]
            for id in ids as? [String] ?? [] {
                guard let work = tasks[id], isOpen(work), work.inForecasts else { continue }
                found[id] = ["predicted_finish_at": finish(work), "reason": NSNull()]
            }
            return (200, json(["as_of": time(0), "forecasts": found]), 0)
        }
        if path.hasPrefix("/v1/workflows/") {
            return (
                200,
                json([
                    "predicted_finish_at": ["p20": time(400), "p50": time(500), "p80": time(600)],
                    "reason": NSNull(), "tasks": [Any](),
                ]), 0
            )
        }
        let id = String(path.dropFirst("/v1/tasks/".count)).removingPercentEncoding!
        guard let work = tasks[id] else { return (404, json(["detail": "not found"]), 0) }
        return (200, json(listed(id, work)), 0)
    }

    // MARK: HTTP

    private func accept(_ connection: NWConnection) {
        connection.start(queue: queue)
        read(connection, Data())
    }

    private func read(_ connection: NWConnection, _ before: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 1 << 20) { [weak self] data, _, end, error in
            guard let self, error == nil, let data, !data.isEmpty else { return connection.cancel() }
            let all = before + data
            if !respond(connection, all), !end { read(connection, all) }
        }
    }

    /// False while the request is not complete.
    private func respond(_ connection: NWConnection, _ data: Data) -> Bool {
        guard let headEnd = data.range(of: Data("\r\n\r\n".utf8)) else { return false }
        let head = String(decoding: data[..<headEnd.lowerBound], as: UTF8.self)
        let length = head.lowercased().split(separator: "\r\n")
            .first { $0.hasPrefix("content-length:") }.flatMap { Int($0.dropFirst(15).trimmingCharacters(in: .whitespaces)) }
        let body = data[headEnd.upperBound...]
        if body.count < length ?? 0 { return false }
        let words = head.split(separator: " ")
        let (method, target) = (String(words[0]), String(words[1]))

        lock.lock()
        defer { lock.unlock() }
        seen.append("\(method) \(target)")
        if target == "/v1/stream" {
            connection.send(
                content: Data("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n".utf8),
                completion: .idempotent)
            streams.append(connection)
            if !mute {
                let hello = json(["seq": 1, "as_of": time(0), "resumed": false, "heartbeat_seconds": 15])
                connection.send(
                    content: Data("retry: 2000\nid: 1\nevent: ready\ndata: ".utf8) + hello + Data("\n\n".utf8),
                    completion: .idempotent)
            }
            return true
        }
        let (status, content, delay) = answer(method, target, Data(body))
        let reply = Data(
            "HTTP/1.1 \(status) X\r\nContent-Type: application/json\r\nContent-Length: \(content.count)\r\nConnection: close\r\n\r\n".utf8) + content
        queue.asyncAfter(deadline: .now() + delay) {
            connection.send(content: reply, completion: .contentProcessed { _ in connection.cancel() })
        }
        return true
    }
}
