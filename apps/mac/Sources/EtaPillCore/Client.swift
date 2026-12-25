// Requests to an eta-api. No key, no cookies, nothing kept on disk.
import Foundation

struct Client: Sendable {
    enum Failure: Error {
        case status(Int)
        case streamEnded
    }

    let server: URL
    /// Waits at most `silence` for the next byte.
    private let streaming: URLSession
    private let requests: URLSession

    init(server: URL, silence: TimeInterval) {
        self.server = server
        func session(patience: TimeInterval) -> URLSession {
            let configuration = URLSessionConfiguration.ephemeral
            configuration.timeoutIntervalForRequest = patience
            configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
            configuration.urlCache = nil
            configuration.httpShouldSetCookies = false
            configuration.connectionProxyDictionary = [:]
            return URLSession(configuration: configuration)
        }
        streaming = session(patience: silence)
        requests = session(patience: 20)
    }

    /// Lets go of the connections.
    func close() {
        streaming.invalidateAndCancel()
        requests.invalidateAndCancel()
    }

    func openTasks() async throws -> TaskList {
        try decode(TaskList.self, from: await get("/v1/tasks?state=open&limit=100"))
    }

    func forecasts(_ ids: [String]) async throws -> ForecastBatch {
        struct Body: Encodable {
            let task_ids: [String]
            let max_age_seconds = 55
        }
        var request = request("/v1/tasks/forecasts")
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(Body(task_ids: ids))
        return try decode(ForecastBatch.self, from: await send(request))
    }

    /// Nil if the run was deleted in the meantime.
    func forecast(_ run: WorkflowRun) async throws -> WorkflowForecast? {
        let path =
            "/v1/workflows/\(escaped(run.workflowID))/forecast?run_id=\(escaped(run.runID))"
            + "&quantiles=0.2,0.5,0.8&max_age_seconds=55"
        return try await unlessMissing { try decode(WorkflowForecast.self, from: await get(path)) }
    }

    /// Nil if it was deleted.
    func task(_ id: String) async throws -> TaskState? {
        try await unlessMissing {
            try decode(
                TaskState.self, from: await get("/v1/tasks/\(escaped(id))?include_events=false"))
        }
    }

    /// Calls `heard` for every message, until the stream ends, fails or falls silent.
    func follow(_ heard: (StreamParser.Message) async throws -> Void) async throws {
        var request = request("/v1/stream")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        let (bytes, response) = try await streaming.bytes(for: request)
        try check(response)
        var parser = StreamParser()
        for try await byte in bytes {
            if let message = parser.push(byte) { try await heard(message) }
        }
        throw Failure.streamEnded
    }

    private func request(_ path: String) -> URLRequest {
        URLRequest(url: URL(string: path, relativeTo: server)!)
    }

    private func get(_ path: String) async throws -> Data { try await send(request(path)) }

    private func send(_ request: URLRequest) async throws -> Data {
        let (data, response) = try await requests.data(for: request)
        try check(response)
        return data
    }

    private func check(_ response: URLResponse) throws {
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else { throw Failure.status(status) }
    }

    private func unlessMissing<T>(_ load: () async throws -> T) async throws -> T? {
        do { return try await load() } catch Failure.status(404) { return nil }
    }
}

/// As `encodeURIComponent` in the dashboard, but for a few characters that need no escaping.
func escaped(_ id: String) -> String {
    let plain = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~")
    return id.addingPercentEncoding(withAllowedCharacters: plain) ?? ""
}

/// Splits server-sent events into messages, byte by byte.
struct StreamParser {
    struct Message: Equatable {
        var event: String
        var data: String
    }

    static let longestLine = 1 << 20
    private var line: [UInt8] = []
    private var event = ""
    private var data: [String] = []
    private var afterReturn = false

    var held: Int { line.count }

    /// The message that this byte completes.
    mutating func push(_ byte: UInt8) -> Message? {
        let isSecondHalf = afterReturn && byte == UInt8(ascii: "\n")
        afterReturn = byte == UInt8(ascii: "\r")
        if isSecondHalf { return nil }
        guard byte == UInt8(ascii: "\n") || afterReturn else {
            if line.count < Self.longestLine { line.append(byte) }
            return nil
        }
        defer { line.removeAll(keepingCapacity: line.count < 4096) }
        if line.isEmpty {
            defer { (event, data) = ("", []) }
            guard !data.isEmpty else { return nil }
            return Message(event: event.isEmpty ? "message" : event, data: data.joined(separator: "\n"))
        }
        let parts = String(decoding: line, as: UTF8.self)
            .split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        var value = parts.count > 1 ? parts[1] : ""
        if value.hasPrefix(" ") { value.removeFirst() }
        switch parts[0] {
        case "event": event = String(value)
        case "data": data.append(String(value))
        default: break
        }
        return nil
    }
}
