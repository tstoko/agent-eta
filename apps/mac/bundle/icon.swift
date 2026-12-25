// Draws AppIcon.icns, the dashboard's clock in the shape of a macOS icon: swift icon.swift AppIcon.icns
import AppKit

let folder = FileManager.default.temporaryDirectory.appendingPathComponent("AgentETA-\(getpid()).iconset")
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
defer { try? FileManager.default.removeItem(at: folder) }

for (points, scale) in [16, 32, 128, 256, 512].flatMap({ size in [(size, 1), (size, 2)] }) {
    let pixels = points * scale
    let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4,
        hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let context = NSGraphicsContext(bitmapImageRep: bitmap)!.cgContext
    // On Apple's grid the shape takes 824 of 1024 units.
    let unit = CGFloat(pixels) / 1024
    context.scaleBy(x: unit, y: unit)
    let shape = CGRect(x: 100, y: 100, width: 824, height: 824)
    context.addPath(CGPath(roundedRect: shape, cornerWidth: 185, cornerHeight: 185, transform: nil))
    context.setFillColor(CGColor(red: 0.043, green: 0.42, blue: 0.38, alpha: 1))
    context.fillPath()
    context.setStrokeColor(CGColor(gray: 1, alpha: 1))
    context.setLineWidth(64)
    context.setLineCap(.round)
    context.setLineJoin(.round)
    context.strokeEllipse(in: shape.insetBy(dx: 180, dy: 180))
    context.move(to: CGPoint(x: 512, y: 654))
    context.addLine(to: CGPoint(x: 512, y: 512))
    context.addLine(to: CGPoint(x: 615, y: 448))
    context.strokePath()
    let name = "icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"
    try bitmap.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent(name))
}
let tool = Process()
tool.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
tool.arguments = ["-c", "icns", folder.path, "-o", CommandLine.arguments[1]]
try tool.run()
tool.waitUntilExit()
exit(tool.terminationStatus)
