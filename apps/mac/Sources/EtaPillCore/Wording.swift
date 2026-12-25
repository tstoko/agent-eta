// How times are said. Ranges are coarse and rounded outwards, so they contain what the server gave.
import Foundation

extension Detail {
    /// What the row says at this moment. After the last known time there is no time any more.
    public func text(at now: Date) -> String {
        switch self {
        case .range(let low, let high):
            guard high > now else { return "taking longer than usual" }
            return rangeText(low.timeIntervalSince(now), high.timeIntervalSince(now)) + " left"
        case .atLeast(let low, let middle):
            guard middle > now else { return "taking longer than usual" }
            guard let least = Span(low.timeIntervalSince(now), .down) else {
                return "could end any time now"
            }
            return "at least \(least.text) left"
        case .learning(let since):
            return soFar(since, now) + "still learning"
        case .outlasted(let since):
            return soFar(since, now) + "longer than usual"
        case .asked(let since):
            guard let since else { return "needs you" }
            let ago = now.timeIntervalSince(since)
            return "needs you, asked " + (ago < 60 ? "just now" : "\(elapsedText(ago)) ago")
        case .silent(let since):
            return "no sign for \(elapsedText(now.timeIntervalSince(since)))"
        case .unknown(let why):
            return why
        }
    }
}

extension Board {
    public func headline(at now: Date) -> String {
        guard let finish = next(at: now)?.finish else {
            return rows.isEmpty ? "Nothing running" : "Nothing to time yet"
        }
        guard finish > now else { return "Next to finish: any moment now" }
        let left = Span(finish.timeIntervalSince(now), .toNearestOrAwayFromZero)
        return "Next to finish: " + (left.map { "about \($0.text)" } ?? "any moment now")
    }
}

/// `3–6 min`, `1 h 10 min – 2 h`, `about 4 min`, `up to 5 s`.
private func rangeText(_ low: Double, _ high: Double) -> String {
    let inSeconds = high <= 90
    let to = Span(high, .up, inSeconds: inSeconds)!
    guard let from = Span(low, .down, inSeconds: inSeconds) else { return "up to \(to.text)" }
    if inSeconds || low >= 60, let near = Span(low, .toNearestOrAwayFromZero, inSeconds: inSeconds),
        near == Span(high, .toNearestOrAwayFromZero, inSeconds: inSeconds)
    {
        return "about \(near.text)"
    }
    if from.parts.count == 1, to.parts.count == 1, from.parts[0].unit == to.parts[0].unit {
        return "\(from.parts[0].value)–\(to.text)"
    }
    return "\(from.text) – \(to.text)"
}

private func soFar(_ since: Date?, _ now: Date) -> String {
    since.map { "\(elapsedText(now.timeIntervalSince($0))) so far, " } ?? ""
}

/// Time that has passed: `under 1 min`, `12 min`, `1 h 2 min`, `2 d`.
private func elapsedText(_ seconds: Double) -> String {
    let minutes = Int(max(0, seconds) / 60)
    if minutes < 1 { return "under 1 min" }
    if minutes < 60 { return "\(minutes) min" }
    if minutes < 48 * 60 { return Span(minutes: minutes).text }
    return "\(minutes / (24 * 60)) d"
}

/// Remaining time in steps: 5 s, 1 min, 10 min from one hour, 1 h from six hours.
private struct Span: Equatable {
    struct Part: Equatable {
        var value: Int
        var unit: String
    }
    var parts: [Part]

    /// Nil if nothing is left after rounding.
    init?(_ seconds: Double, _ rule: FloatingPointRoundingRule, inSeconds: Bool? = nil) {
        func steps(_ size: Double) -> Int { Int((seconds / size).rounded(rule)) * Int(size) }
        guard seconds > 0, steps(5) > 0 else { return nil }
        if inSeconds ?? false || steps(5) < 60 {
            parts = [Part(value: steps(5), unit: "s")]
        } else if steps(60) < 3600 {
            parts = [Part(value: steps(60) / 60, unit: "min")]
        } else if steps(600) < 6 * 3600 {
            parts = Span(minutes: steps(600) / 60).parts
        } else {
            parts = Span(minutes: steps(3600) / 60).parts
        }
    }

    init(minutes: Int) {
        parts = [Part(value: minutes / 60, unit: "h"), Part(value: minutes % 60, unit: "min")]
            .filter { $0.value > 0 }
    }

    var text: String { parts.map { "\($0.value) \($0.unit)" }.joined(separator: " ") }
}

/// Time of day, to tell two rows of the same name apart.
func clock(_ date: Date, seconds: Bool, in zone: TimeZone) -> String {
    let style = Date.FormatStyle(locale: Locale(identifier: "en_GB"), timeZone: zone)
        .hour(.twoDigits(amPM: .omitted)).minute(.twoDigits)
    return date.formatted(seconds ? style.second(.twoDigits) : style)
}
