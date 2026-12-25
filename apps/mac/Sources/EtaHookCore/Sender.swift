import Foundation

private let defaultServer = "http://127.0.0.1:8791"
/// More waiting events than this and the oldest go.
private let cap = 5_000
private let batchSize = 500
private let logLimit = 1_000_000

/// The server's address: the standard one, or the one given in its place. Only this computer's own:
/// whatever the environment says, nothing is sent elsewhere. Nil if the given one cannot be used; it
/// does not mean the standard one, which would get reports that were meant for another.
public func serverURL(_ value: String?) -> URL? {
    guard let value, !value.isEmpty else { return URL(string: defaultServer) }
    guard let url = URL(string: value), ["http", "https"].contains(url.scheme),
        ["127.0.0.1", "localhost", "::1"].contains(url.host(percentEncoded: false)?.trimmingCharacters(in: .init(charactersIn: "[]")))
    else { return nil }
    return url
}

/// Sends the waiting events, oldest first, for at most `budget`. One process at a time; the
/// others return at once and leave their events to it.
public func flush(spool: URL, to server: URL, budget: Duration) {
    let sender = Sender(spool: spool, server: server, deadline: ContinuousClock.now + budget)
    // Again after letting go of the lock: a hook may have added an event and found it taken.
    while !sender.waiting().isEmpty, sender.timeLeft > 0, sender.drain() {}
}

private struct Sender {
    let spool: URL
    let server: URL
    let deadline: ContinuousClock.Instant

    private struct File {
        var url: URL
        var event: [String: Any]
        var workflowName: String?
    }

    var timeLeft: Double {
        let left = deadline - ContinuousClock.now
        return Double(left.components.seconds) + Double(left.components.attoseconds) / 1e18
    }

    func waiting() -> [URL] {
        ((try? FileManager.default.contentsOfDirectory(atPath: spool.path)) ?? [])
            .filter { $0.hasSuffix(".json") }
            .sorted()
            .map { spool.appending(path: $0) }
    }

    /// True if everything that was there is gone; false if it is someone else's turn or the
    /// server cannot take it now.
    func drain() -> Bool {
        guard let lock = Files.Lock(spool.appending(path: ".send.lock")) else { return false }
        defer { withExtendedLifetime(lock) {} }
        var files = waiting()
        if files.count > cap {
            files.prefix(files.count - cap).forEach(remove)
            log("dropped \(files.count - cap)")
            files.removeFirst(files.count - cap)
        }
        while !files.isEmpty {
            guard timeLeft > 0.02 else { return false }
            let batch = files.prefix(batchSize).compactMap(read)
            if !batch.isEmpty, !send(batch) { return false }
            files = waiting()
        }
        return true
    }

    private func read(_ url: URL) -> File? {
        guard let data = try? Data(contentsOf: url),
            let file = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            let event = file["event"] as? [String: Any]
        else {
            remove(url)
            log("unreadable 1")
            return nil
        }
        return File(url: url, event: event, workflowName: file["workflow_name"] as? String)
    }

    /// False if the events have to wait.
    private func send(_ batch: [File]) -> Bool {
        guard nameWorkflows(batch) else { return false }
        guard let (code, body) = post("v1/events", ["events": batch.map(\.event)]) else { return false }
        switch code {
        case 200..<300:
            batch.map(\.url).forEach(remove)
            if let answer = object(body), (answer["conflicts"] as? Int ?? 0) > 0 {
                log("refused conflict")
            }
            return true
        case 422:
            // Nothing of the batch was stored. Without the invalid ones it will be.
            let detail = object(body)?["detail"] as? [String: Any]
            let invalid = Set((detail?["invalid"] as? [[String: Any]] ?? []).compactMap { $0["index"] as? Int })
                .filter { batch.indices.contains($0) }
            if invalid.isEmpty { return oneByOne(batch, code) }
            invalid.map { batch[$0].url }.forEach(remove)
            log("refused 422")
            return true
        case 400, 409, 413:
            return oneByOne(batch, code)
        default:
            // Not about the events: a server that is starting, or set up in another way.
            if code < 500 { log("kept \(code)") }
            return false
        }
    }

    private func oneByOne(_ batch: [File], _ first: Int) -> Bool {
        if batch.count == 1 {
            remove(batch[0].url)
            log("refused \(first)")
            return true
        }
        for file in batch {
            guard timeLeft > 0.02, let (code, _) = post("v1/events", ["events": [file.event]]) else { return false }
            guard (200..<300).contains(code) || [400, 409, 413, 422].contains(code) else { return false }
            remove(file.url)
            if code >= 300 { log("refused \(code)") }
        }
        return true
    }

    /// The folder's name for each project whose run starts here. 409: it has a name already.
    private func nameWorkflows(_ batch: [File]) -> Bool {
        var named: Set<String> = []
        for file in batch {
            guard let name = file.workflowName, let id = file.event["workflow_id"] as? String,
                named.insert(id).inserted
            else { continue }
            guard let (code, _) = post("v1/workflows", ["workflow_id": id, "name": name]), code < 500 else {
                return false
            }
            if code >= 300, code != 409 { log("workflow \(code)") }
        }
        return true
    }

    /// Nil if there was no answer in time.
    private func post(_ path: String, _ body: [String: Any]) -> (Int, Data)? {
        let seconds = timeLeft
        guard seconds > 0, let data = try? JSONSerialization.data(withJSONObject: body) else { return nil }
        var request = URLRequest(url: server.appending(path: path), timeoutInterval: seconds)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = data
        let answer = Answer()
        let task = session.dataTask(with: request) { data, response, _ in
            if let response = response as? HTTPURLResponse {
                answer.value = (response.statusCode, data ?? Data())
            }
            answer.done.signal()
        }
        task.delegate = answer
        task.resume()
        if answer.done.wait(timeout: .now() + seconds) == .timedOut {
            task.cancel()
            return nil
        }
        return answer.value
    }

    private let session: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.connectionProxyDictionary = [:]
        settings.urlCache = nil
        settings.httpCookieStorage = nil
        return URLSession(configuration: settings)
    }()

    private final class Answer: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
        let done = DispatchSemaphore(value: 0)
        var value: (Int, Data)?

        /// A redirect could lead off this computer.
        func urlSession(
            _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
            newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
        ) {
            completionHandler(nil)
        }
    }

    private func object(_ data: Data) -> [String: Any]? {
        try? JSONSerialization.jsonObject(with: data) as? [String: Any]
    }

    private func remove(_ url: URL) {
        unlink(url.path)
    }

    /// One line with what happened and a status code or a count; never anything of an event.
    private func log(_ words: String) {
        let folder = spool.deletingLastPathComponent().appending(path: "logs")
        try? Files.makeFolder(folder)
        let file = folder.appending(path: "hook.log")
        var status = stat()
        let full = stat(file.path, &status) == 0 && status.st_size > logLimit
        let descriptor = open(file.path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC | (full ? O_TRUNC : 0), 0o600)
        guard descriptor >= 0 else { return }
        fchmod(descriptor, 0o600)
        let line = "\(Date().formatted(.iso8601)) \(words)\n"
        _ = line.withCString { write(descriptor, $0, strlen($0)) }
        close(descriptor)
    }
}
