// Render one page of a PDF to PNG with macOS PDFKit (no extra installs).
//   swift shots/render-pdf-page.swift <in.pdf> <page, 1-based> <out.png> [dpi=200]
//   swift shots/render-pdf-page.swift <in.pdf>            # prints the page count and sizes
import AppKit
import PDFKit

let a = CommandLine.arguments
guard a.count >= 2, let doc = PDFDocument(url: URL(fileURLWithPath: a[1])) else { print("cannot open PDF"); exit(1) }
if a.count == 2 {
  print("\(doc.pageCount) pages")
  for i in 0..<doc.pageCount { let b = doc.page(at: i)!.bounds(for: .mediaBox); print("  \(i + 1): \(Int(b.width)) × \(Int(b.height)) pt") }
  exit(0)
}
let index = Int(a[2])! - 1
let dpi = a.count > 4 ? Double(a[4])! : 200
guard let page = doc.page(at: index) else { print("no page \(index + 1)"); exit(1) }
let box = page.bounds(for: .mediaBox)
let s = dpi / 72
let w = Int(box.width * s), h = Int(box.height * s)
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8, samplesPerPixel: 4,
                           hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
let ctx = NSGraphicsContext(bitmapImageRep: rep)!
let cg = ctx.cgContext
cg.setFillColor(NSColor.white.cgColor)
cg.fill(CGRect(x: 0, y: 0, width: w, height: h))
cg.scaleBy(x: s, y: s)
page.draw(with: .mediaBox, to: cg)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: a[3]))
print("wrote \(a[3]) (\(w) × \(h))")
