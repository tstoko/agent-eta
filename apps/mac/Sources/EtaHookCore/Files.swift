import Foundation

/// The few file operations of the helper. Folders it makes have mode 0700, files 0600.
enum Files {
    static func makeFolder(_ folder: URL) throws {
        var missing: [URL] = []
        var next = folder.standardizedFileURL
        while next.path != "/", !FileManager.default.fileExists(atPath: next.path) {
            missing.append(next)
            next.deleteLastPathComponent()
        }
        for folder in missing.reversed() {
            // Another hook may make the same folder at the same moment.
            if mkdir(folder.path, 0o700) != 0, errno != EEXIST {
                throw POSIXError(.init(rawValue: errno) ?? .EIO)
            }
            chmod(folder.path, 0o700)
        }
    }

    /// The file appears complete or not at all.
    static func write(_ data: Data, to file: URL) throws {
        let temporary = file.deletingLastPathComponent().appending(path: ".\(UUID().uuidString).tmp")
        let descriptor = open(temporary.path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0o600)
        guard descriptor >= 0 else { throw POSIXError(.init(rawValue: errno) ?? .EIO) }
        fchmod(descriptor, 0o600)
        let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
        do {
            try handle.write(contentsOf: data)
            try handle.close()
        } catch {
            unlink(temporary.path)
            throw error
        }
        if rename(temporary.path, file.path) != 0 {
            unlink(temporary.path)
            throw POSIXError(.init(rawValue: errno) ?? .EIO)
        }
    }

    /// Held until the object is released or the process ends.
    final class Lock {
        private let descriptor: Int32

        /// Nil if another process holds it for longer than `wait`, or the file cannot be opened.
        init?(_ file: URL, wait: Duration = .zero) {
            descriptor = open(file.path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
            guard descriptor >= 0 else { return nil }
            fchmod(descriptor, 0o600)
            let deadline = ContinuousClock.now + wait
            while flock(descriptor, LOCK_EX | LOCK_NB) != 0 {
                guard ContinuousClock.now < deadline else {
                    close(descriptor)
                    return nil
                }
                usleep(2_000)
            }
        }

        deinit {
            close(descriptor)
        }
    }
}
