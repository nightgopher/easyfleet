// Alice only. Decode a bounded thumbnail, recognize text locally, never save the image.
import Foundation
import ImageIO
import Vision

let bytes = FileHandle.standardInput.readDataToEndOfFile()
guard bytes.count <= 4_000_000, let source = CGImageSourceCreateWithData(bytes as CFData, nil),
      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
          kCGImageSourceCreateThumbnailFromImageAlways: true,
          kCGImageSourceCreateThumbnailWithTransform: true,
          kCGImageSourceThumbnailMaxPixelSize: 2600
      ] as CFDictionary) else { exit(1) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
try VNImageRequestHandler(cgImage: image).perform([request])
for observation in request.results ?? [] {
    if let line = observation.topCandidates(1).first, line.confidence > 0.25 {
        print(line.string)
    }
}
