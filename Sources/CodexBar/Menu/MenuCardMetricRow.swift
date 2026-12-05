import CodexBarCore
import SwiftUI

struct MetricRow: View {
    let metric: UsageMenuCardView.Model.Metric
    let layoutMetric: UsageMenuCardView.Model.Metric
    let title: String
    let progressColor: Color
    var isRetainedMeasurement = false
    var compact = false
    @Environment(\.menuItemHighlighted) private var isHighlighted

    /// Synthetic credit lanes refresh independently of quota measurements.
    var barTint: Color {
        (self.metric.retainedMeasurementOverride ?? (self.isRetainedMeasurement && !self.metric.isSyntheticCreditLane))
            ? UsageMenuCardView.Model.staleProgressColor : self.progressColor
    }

    var body: some View {
        let presentation = self.metric.linePresentation(title: self.title)
        let layoutPresentation = self.layoutMetric.linePresentation(title: self.title)
        VStack(alignment: .leading, spacing: 6) {
            if let statusText = self.metric.statusText {
                Text(self.title)
                    .font(.body)
                    .fontWeight(.medium)
                Text(statusText)
                    .font(.footnote)
                    .foregroundStyle(MenuHighlightStyle.secondary(self.isHighlighted))
                    .lineLimit(1)
            } else {
                MetricRowHeader(
                    title: self.title,
                    layoutTitle: self.title,
                    resetText: self.compact ? nil : self.metric.popupResetText,
                    layoutResetText: self.compact ? nil : self.layoutMetric.popupResetText,
                    isHighlighted: self.isHighlighted,
                    percentText: self.metric.percentLabel,
                    layoutPercentText: self.layoutMetric.percentLabel)
                VStack(spacing: 3) {
                    UsageProgressBar(
                        percent: self.metric.percent,
                        tint: self.barTint,
                        accessibilityLabel: self.metric.percentStyle.accessibilityLabel,
                        pacePercent: self.metric.pacePercent,
                        paceOnTop: self.metric.paceOnTop,
                        warningMarkerPercents: self.metric.warningMarkerPercents,
                        workdayMarkerPercents: self.metric.workdayMarkerPercents,
                        workdayTickAppearance: self.metric.workdayTickAppearance)
                    if !self.compact, let resetsAt = self.metric.weeklyResetDate {
                        WeeklyResetBar(resetsAt: resetsAt)
                    }
                }
                if !self.compact, let layoutMetaText = layoutPresentation.metaText {
                    self.layoutPreservingText(
                        presentation.metaText,
                        layoutText: layoutMetaText,
                        lineLimit: 2)
                }
                if !self.compact, let layoutDetailText = self.layoutMetric.detailText {
                    self.layoutPreservingText(
                        self.metric.detailText,
                        layoutText: layoutDetailText,
                        lineLimit: 1)
                }
                if !self.compact, let layoutTarget = self.layoutMetric.dailyTargetText {
                    self.layoutPreservingText(self.metric.dailyTargetText, layoutText: layoutTarget, lineLimit: 2)
                }
            }
        }
        .help(self.metric.helpText ?? "")
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(self.metric.cardStyle ? 10 : 0)
        .background(self.metric.cardStyle ? Color.secondary.opacity(self.isHighlighted ? 0.2 : 0.08) : Color.clear)
        .clipShape(RoundedRectangle(cornerRadius: self.metric.cardStyle ? 10 : 0))
    }

    private func layoutPreservingText(
        _ text: String?,
        layoutText: String,
        lineLimit: Int) -> some View
    {
        Text(layoutText)
            .monospacedDigit()
            .font(.footnote)
            .lineLimit(lineLimit)
            .fixedSize(horizontal: false, vertical: true)
            .hidden()
            // Freeze the measured height, but let updates use the entire metric row width.
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .topLeading) {
                if let text, !text.isEmpty {
                    Text(text)
                        .monospacedDigit()
                        .font(.footnote)
                        .foregroundStyle(MenuHighlightStyle.secondary(self.isHighlighted))
                        .lineLimit(lineLimit)
                        .truncationMode(.tail)
                }
            }
            .clipped()
    }
}

struct WeeklyResetBar: View {
    let resetsAt: Date
    @Environment(\.menuItemHighlighted) private var isHighlighted

    nonisolated static func remainingFraction(until reset: Date, at date: Date) -> Double {
        (reset.timeIntervalSince(date) / (7 * 24 * 60 * 60)).clamped(to: 0...1)
    }

    var body: some View {
        TimelineView(.everyMinute) { context in
            let fraction = Self.remainingFraction(until: self.resetsAt, at: context.date)
            GeometryReader { geometry in
                ZStack(alignment: .leading) {
                    Capsule().fill(MenuHighlightStyle.progressTrack(self.isHighlighted))
                    Capsule().fill(MenuHighlightStyle.secondary(self.isHighlighted))
                        .frame(width: geometry.size.width * fraction)
                }
            }
            .frame(height: 4)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(L("%@: %@", L("Weekly"), L("reset_times_countdown")))
            .accessibilityValue(UsageFormatter.resetCountdownDuration(from: self.resetsAt, now: context.date))
        }
    }
}
