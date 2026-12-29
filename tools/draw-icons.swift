import AppKit
// Draws this program's two icons: the menu bar image and the app icon. Both are original drawings.
// The results are committed (src/civ6_turn_announcer/MenuBarIcon.png and AppIcon.icns); run this only to change them.
// Designs live in a box 100 units tall and `w` units wide, origin bottom-left, one colour (a template image).
func poly(_ pts: [(CGFloat, CGFloat)]) -> NSBezierPath { let p = NSBezierPath(); p.move(to: NSPoint(x: pts[0].0, y: pts[0].1)); for q in pts.dropFirst() { p.line(to: NSPoint(x: q.0, y: q.1)) }; p.close(); return p }
func arc(_ cx: CGFloat, _ cy: CGFloat, _ r: CGFloat, _ a0: CGFloat, _ a1: CGFloat, _ w: CGFloat) { let p = NSBezierPath(); p.appendArc(withCenter: NSPoint(x: cx, y: cy), radius: r, startAngle: a0, endAngle: a1); p.lineWidth = w; p.lineCapStyle = .round; p.stroke() }
// A megaphone seen from the side, mouth to the right, filling x0...x1.
func horn(_ x0: CGFloat, _ x1: CGFloat, mouth: CGFloat = 46, neck: CGFloat = 15) -> NSBezierPath {
    let p = poly([(x0 + 10, 50 - neck), (x1, 50 - mouth), (x1, 50 + mouth), (x0 + 10, 50 + neck)])
    p.lineJoinStyle = .round
    p.append(NSBezierPath(roundedRect: NSRect(x: x0, y: 50 - neck - 2, width: 13, height: 2 * neck + 4), xRadius: 3, yRadius: 3))
    return p
}
func grip(_ x0: CGFloat) -> NSBezierPath { poly([(x0 + 20, 36), (x0 + 34, 30), (x0 + 30, 6), (x0 + 18, 6)]) }
func label(_ s: String, font: String, size: CGFloat, in r: NSRect, knockOut: Bool, tracking: CGFloat = 0) {
    let f = NSFont(name: font, size: size) ?? NSFont.systemFont(ofSize: size, weight: .black)
    let a = NSAttributedString(string: s, attributes: [.font: f, .foregroundColor: NSColor.black, .kern: tracking])
    let sz = a.size()
    let ctx = NSGraphicsContext.current!.cgContext
    ctx.saveGState(); if knockOut { ctx.setBlendMode(.destinationOut) }
    a.draw(at: NSPoint(x: r.midX - sz.width / 2, y: r.midY - sz.height / 2 + f.descender * -0.12))
    ctx.restoreGState()
}
let sans = "HelveticaNeue-CondensedBlack", serif = "Baskerville-Bold", roman = "TimesNewRomanPS-BoldMT"
func waves(_ x: CGFloat, _ n: Int, _ w: CGFloat = 7, spread: CGFloat = 38, step: CGFloat = 15) { for i in 0..<n { arc(x - 6, 50, 16 + CGFloat(i) * step, -spread, spread, w) } }
let designs: [(String, CGFloat, () -> Void)] = [
    ("Wide horn, two waves", 178, { horn(2, 132, mouth: 46, neck: 17).fill(); label("CIV", font: sans, size: 58, in: NSRect(x: 36, y: 12, width: 94, height: 76), knockOut: true, tracking: 1); waves(140, 2) }),
    ("Wide horn, three waves", 194, { horn(2, 132, mouth: 46, neck: 17).fill(); label("CIV", font: sans, size: 58, in: NSRect(x: 36, y: 12, width: 94, height: 76), knockOut: true, tracking: 1); waves(140, 3) }),
    ("Wide horn with a grip, two waves", 178, { horn(2, 132, mouth: 46, neck: 17).fill(); grip(4).fill(); label("CIV", font: sans, size: 58, in: NSRect(x: 36, y: 12, width: 94, height: 76), knockOut: true, tracking: 1); waves(140, 2) }),
    ("Compact horn, two waves", 146, { horn(2, 98).fill(); label("CIV", font: sans, size: 46, in: NSRect(x: 34, y: 20, width: 62, height: 60), knockOut: true); waves(106, 2) }),
    ("Wide horn, two heavier waves", 182, { horn(2, 132, mouth: 46, neck: 17).fill(); label("CIV", font: sans, size: 58, in: NSRect(x: 36, y: 12, width: 94, height: 76), knockOut: true, tracking: 1); waves(140, 2, 10, spread: 34, step: 19) }),
    ("Wide horn, Roman serif, two waves", 178, { horn(2, 132, mouth: 46, neck: 17).fill(); label("CIV", font: roman, size: 46, in: NSRect(x: 36, y: 12, width: 92, height: 76), knockOut: true, tracking: 1); waves(140, 2) }),
]
func image(_ d: (String, CGFloat, () -> Void), height: CGFloat, color: NSColor, scale: CGFloat = 2) -> NSImage {
    let w = height * d.1 / 100
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(ceil(w * scale)), pixelsHigh: Int(ceil(height * scale)), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: w, height: height)
    let old = NSGraphicsContext.current
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let t = NSAffineTransform(); t.scale(by: height / 100); t.concat()
    NSColor.black.set(); d.2()
    // recolour: keep the shape, replace the ink
    NSGraphicsContext.current!.cgContext.setBlendMode(.sourceIn); color.setFill(); NSBezierPath(rect: NSRect(x: 0, y: 0, width: d.1, height: 100)).fill()
    NSGraphicsContext.current = old
    let img = NSImage(size: rep.size); img.addRepresentation(rep); return img
}
// Usage:  swift tools/draw-icons.swift menubar OUT.png     the menu bar image, 18 pt tall, drawn at 4x
//         swift tools/draw-icons.swift app OUT.png         the app icon, 1024 px
//         swift tools/draw-icons.swift sheet OUT.png       the sheet of choices this design was picked from
let chosen = designs[5]  // "Wide horn, Roman serif, two waves" (John, 2026-12-29: "use #6")
let mode = CommandLine.arguments[1], out = URL(fileURLWithPath: CommandLine.arguments[2])
func write(_ img: NSImage) { try! (img.representations[0] as! NSBitmapImageRep).representation(using: .png, properties: [:])!.write(to: out) }
if mode == "menubar" { write(image(chosen, height: 18, color: .black, scale: 4)); exit(0) }
if mode == "app" {
    let size: CGFloat = 1024
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: size, height: size)
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let shape = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
    let shadow = NSShadow(); shadow.shadowColor = NSColor.black.withAlphaComponent(0.3); shadow.shadowBlurRadius = 24; shadow.shadowOffset = NSSize(width: 0, height: -12)
    NSGraphicsContext.saveGraphicsState(); shadow.set(); NSColor(calibratedRed: 0.10, green: 0.22, blue: 0.45, alpha: 1).setFill(); shape.fill(); NSGraphicsContext.restoreGraphicsState()
    NSGradient(colors: [NSColor(calibratedRed: 0.16, green: 0.38, blue: 0.70, alpha: 1), NSColor(calibratedRed: 0.06, green: 0.14, blue: 0.34, alpha: 1)])!.draw(in: shape, angle: -90)
    let mark = image(chosen, height: 370, color: NSColor(calibratedRed: 1.0, green: 0.86, blue: 0.45, alpha: 1), scale: 1)
    mark.draw(at: NSPoint(x: (size - mark.size.width) / 2, y: (size - mark.size.height) / 2), from: .zero, operation: .sourceOver, fraction: 1)
    try! rep.representation(using: .png, properties: [:])!.write(to: out); exit(0)
}
func text(_ s: String, _ p: NSPoint, _ size: CGFloat, _ color: NSColor = .black, bold: Bool = false) { (s as NSString).draw(at: p, withAttributes: [.font: bold ? NSFont.boldSystemFont(ofSize: size) : NSFont.systemFont(ofSize: size), .foregroundColor: color]) }
let cols = 2, cellW: CGFloat = 600, cellH: CGFloat = 190
let rows = Int(ceil(Double(designs.count) / Double(cols)))
let W = CGFloat(cols) * cellW, H = CGFloat(rows) * cellH + 70
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(W * 2), pixelsHigh: Int(H * 2), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
rep.size = NSSize(width: W, height: H)
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSColor.white.setFill(); NSRect(x: 0, y: 0, width: W, height: H).fill()
text("Round 4: CIV in the megaphone, with sound coming out", NSPoint(x: 16, y: H - 34), 16, .black, bold: true)
text("Left: enlarged. Middle: true menu bar size (18 pt) on a light and a dark bar. Right: that same true-size image magnified 4x, so you can judge whether the letters survive.", NSPoint(x: 16, y: H - 56), 11, NSColor(white: 0.3, alpha: 1))
for (i, d) in designs.enumerated() {
    let x = CGFloat(i % cols) * cellW, y = H - 70 - CGFloat(i / cols + 1) * cellH
    NSColor(white: 0.85, alpha: 1).setStroke(); NSBezierPath(rect: NSRect(x: x + 6, y: y + 6, width: cellW - 12, height: cellH - 12)).stroke()
    text("\(i + 1)", NSPoint(x: x + 16, y: y + cellH - 42), 22, .black, bold: true)
    text(d.0, NSPoint(x: x + 16, y: y + 14), 12, NSColor(white: 0.25, alpha: 1))
    let big = image(d, height: 84, color: .black); big.draw(at: NSPoint(x: x + 50, y: y + 54), from: .zero, operation: .sourceOver, fraction: 1)
    for (j, dark) in [false, true].enumerated() {
        let fg: NSColor = dark ? .white : NSColor(white: 0.1, alpha: 1), bg = dark ? NSColor(white: 0.13, alpha: 1) : NSColor(white: 0.93, alpha: 1)
        let small = image(d, height: 18, color: fg)
        let bar = NSRect(x: x + 240, y: y + 108 - CGFloat(j) * 40, width: 110, height: 26)
        bg.setFill(); NSBezierPath(roundedRect: bar, xRadius: 5, yRadius: 5).fill()
        small.draw(at: NSPoint(x: bar.midX - small.size.width / 2, y: bar.midY - 9), from: .zero, operation: .sourceOver, fraction: 1)
        let zoom = NSRect(x: x + 370, y: y + 104 - CGFloat(j) * 78 - 14, width: 210, height: 76)
        bg.setFill(); NSBezierPath(roundedRect: zoom, xRadius: 6, yRadius: 6).fill()
        NSGraphicsContext.current!.imageInterpolation = .none
        small.draw(in: NSRect(x: zoom.midX - small.size.width * 2, y: zoom.midY - 36, width: small.size.width * 4, height: 72), from: .zero, operation: .sourceOver, fraction: 1)
        NSGraphicsContext.current!.imageInterpolation = .default
    }
}
try! rep.representation(using: .png, properties: [:])!.write(to: out)
