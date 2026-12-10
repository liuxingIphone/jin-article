// 手机长截图行级 OCR：输出 文本 + 像素坐标(左上原点) + 置信度 + 字符宽度
// 用法: swift ocr_lines.swift <image.png> [yOffset]
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count >= 2 else {
    FileHandle.standardError.write("usage: ocr_lines <image> [yOffset]\n".data(using: .utf8)!)
    exit(2)
}
let path = args[1]
let yOffset = args.count >= 3 ? (Double(args[2]) ?? 0) : 0

guard let img = NSImage(contentsOfFile: path),
      let tiff = img.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let cg = rep.cgImage else {
    FileHandle.standardError.write("cannot load image\n".data(using: .utf8)!)
    exit(3)
}

let W = Double(cg.width), H = Double(cg.height)
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = true
req.recognitionLanguages = ["zh-Hans", "en-US"]

let handler = VNImageRequestHandler(cgImage: cg, options: [:])
do { try handler.perform([req]) } catch {
    FileHandle.standardError.write("vision failed: \(error)\n".data(using: .utf8)!)
    exit(4)
}

var out: [[String: Any]] = []
for obs in (req.results ?? []) {
    guard let cand = obs.topCandidates(1).first else { continue }
    let bb = obs.boundingBox                      // 归一化，原点左下
    let x = bb.minX * W
    let w = bb.width * W
    let h = bb.height * H
    let yTop = (1.0 - bb.maxY) * H + yOffset      // 转成左上原点，并加上分块偏移

    // 逐字符宽度：用于判断末位是否为被误识的窄图标
    var chars: [[Any]] = []
    let s = cand.string
    var idx = s.startIndex
    while idx < s.endIndex {
        let next = s.index(after: idx)
        let r = idx..<next
        if let cb = try? cand.boundingBox(for: r) {
            let cbx = cb.boundingBox.minX * W
            let cbw = cb.boundingBox.width * W
            chars.append([String(s[idx]), (cbx * 10).rounded() / 10, (cbw * 10).rounded() / 10])
        } else {
            chars.append([String(s[idx]), 0.0, 0.0])
        }
        idx = next
    }

    out.append([
        "text": s,
        "x": (x * 10).rounded() / 10,
        "y": (yTop * 10).rounded() / 10,
        "w": (w * 10).rounded() / 10,
        "h": (h * 10).rounded() / 10,
        "conf": (Double(cand.confidence) * 1000).rounded() / 1000,
        "chars": chars,
    ])
}

let data = try JSONSerialization.data(withJSONObject: out, options: [])
FileHandle.standardOutput.write(data)
