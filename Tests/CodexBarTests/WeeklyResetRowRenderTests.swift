import AppKit
import SwiftUI
import Testing
@testable import CodexBar

@MainActor
struct WeeklyResetRowRenderTests {
    @Test
    func `weekly menu renders independent quota and time bars and a timestamp`() throws {
        let reset = Date.now.addingTimeInterval(84 * 3600)
        let first = try self.render(reset: reset)
        let later = try self.render(reset: reset.addingTimeInterval(24 * 3600))
        let quota = try #require(self.fillRows(first, fraction: 0.8, isBlue: true).first)
        let time = try #require(self.fillRows(first, fraction: 0.5, isBlue: false).first)
        #expect(quota < time)
        #expect(!self.fillRows(later, fraction: 4.5 / 7, isBlue: false).isEmpty)
        // The relative label is fixed. A different date must also change the right-hand header.
        let changed = (0..<quota).contains { y in
            (150..<300).contains { x in first.colorAt(x: x, y: y) != later.colorAt(x: x, y: y) }
        }
        #expect(changed)
    }

    private func render(reset: Date) throws -> NSBitmapImageRep {
        var metric = UsageMenuCardView.Model.Metric(
            id: "secondary",
            title: "Weekly",
            percent: 80,
            percentStyle: .left,
            resetText: "Resets soon",
            detailText: nil,
            detailLeftText: nil,
            detailRightText: nil,
            pacePercent: nil,
            paceOnTop: true)
        metric.weeklyResetDate = reset
        let row = MetricRow(metric: metric, layoutMetric: metric, title: "Weekly", progressColor: .blue)
            .frame(width: 300).background(Color.black).environment(\.colorScheme, .dark)
        let renderer = ImageRenderer(content: row)
        renderer.scale = 1
        return try NSBitmapImageRep(cgImage: #require(renderer.cgImage))
    }

    private func fillRows(_ image: NSBitmapImageRep, fraction: Double, isBlue: Bool) -> [Int] {
        let edge = Int(fraction * Double(image.pixelsWide))
        return (0..<image.pixelsHigh).filter { y in
            guard let fill = image.colorAt(x: 8, y: y)?.usingColorSpace(.deviceRGB),
                  let track = image.colorAt(x: 292, y: y)?.usingColorSpace(.deviceRGB),
                  fill.blueComponent > track.blueComponent + 0.15,
                  (fill.blueComponent > fill.redComponent + 0.2) == isBlue else { return false }
            return image.colorAt(x: edge - 6, y: y) == image.colorAt(x: 8, y: y) &&
                image.colorAt(x: edge + 6, y: y) == image.colorAt(x: 292, y: y)
        }
    }
}
