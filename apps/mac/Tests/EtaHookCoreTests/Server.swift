import Foundation

/// A local HTTP server that answers as the test says, or never.
final class Server: @unchecked Sendable {
    struct Request: Sendable {
        var path: String
        var body: Data

        var events: [[String: Any]] {
            (try? JSONSerialization.jsonObject(with: body) as? [String: Any])??["events"] as? [[String: Any]] ?? []
        }
    }

    enum Answer {
        case status(Int, String = "{}")
        case redirect(String)
        case silence
    }

    private let lock = NSLock()
    private var seen: [Request] = []
    private var open: [Int32] = []
    private let listener: Int32
    private let answer: @Sendable (Request) -> Answer
    let port: UInt16

    var url: URL { URL(string: "http://127.0.0.1:\(port)")! }
    var requests: [Request] { lock.withLock { seen } }
    var eventRequests: [Request] { requests.filter { $0.path == "/v1/events" } }

    init(_ answer: @escaping @Sendable (Request) -> Answer) throws {
        self.answer = answer
        let descriptor = socket(AF_INET, SOCK_STREAM, 0)
        listener = descriptor
        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(descriptor, $0, length) == 0 && listen(descriptor, 16) == 0
                    && getsockname(descriptor, $0, &length) == 0
            }
        }
        guard bound else { throw POSIXError(.EADDRINUSE) }
        port = UInt16(bigEndian: address.sin_port)
        Thread.detachNewThread { [self] in
            while case let connection = accept(listener, nil, nil), connection >= 0 {
                Thread.detachNewThread { self.serve(connection) }
            }
        }
    }

    private func serve(_ connection: Int32) {
        var one: Int32 = 1
        setsockopt(connection, SOL_SOCKET, SO_NOSIGPIPE, &one, 4)
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 65536)
        while true {
            if let end = data.firstRange(of: Data("\r\n\r\n".utf8)) {
                let head = String(decoding: data[..<end.lowerBound], as: UTF8.self)
                let length = head.split(separator: "\r\n")
                    .first { $0.lowercased().hasPrefix("content-length:") }
                    .flatMap { Int($0.split(separator: ":")[1].trimmingCharacters(in: .whitespaces)) } ?? 0
                if data.count - end.upperBound >= length {
                    let path = String(head.split(separator: " ")[1])
                    reply(connection, to: Request(path: path, body: Data(data[end.upperBound...])))
                    return
                }
            }
            let count = read(connection, &buffer, buffer.count)
            guard count > 0 else { break }
            data.append(contentsOf: buffer[..<count])
        }
        close(connection)
    }

    private func reply(_ connection: Int32, to request: Request) {
        lock.withLock { seen.append(request) }
        let text: String
        switch answer(request) {
        case .silence:
            lock.withLock { open.append(connection) }
            return
        case .redirect(let to):
            text = "HTTP/1.1 307 Temporary Redirect\r\nLocation: \(to)\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        case .status(let code, let body):
            text = "HTTP/1.1 \(code) X\r\nContent-Type: application/json\r\nContent-Length: \(body.utf8.count)\r\nConnection: close\r\n\r\n\(body)"
        }
        _ = text.withCString { write(connection, $0, strlen($0)) }
        close(connection)
    }

    deinit {
        close(listener)
        open.forEach { close($0) }
    }
}
