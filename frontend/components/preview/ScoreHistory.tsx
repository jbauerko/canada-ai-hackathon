"use client";

/**
 * DESIGN MOCK (/preview/patient): the risk-estimate evolution as evidence
 * arrived — a small inline SVG in the printed-chart language. One blue
 * trace through the assessments, a soft blue confidence span per point,
 * mono axis labels, and the current estimate emphasized. This is the
 * picture of the product's core claim: the profile grows, the estimate
 * moves, the interval narrows.
 *
 * English-only by design; the /preview mock intentionally skips lib/i18n.
 */

import type { ScoreHistoryPoint } from "@/lib/preview-data";
import { ECG_BLUE } from "../chart";

const WIDTH = 640;
const HEIGHT = 210;
const PAD = { left: 34, right: 16, top: 14, bottom: 32 };
const PLOT_W = WIDTH - PAD.left - PAD.right;
const PLOT_H = HEIGHT - PAD.top - PAD.bottom;

const x = (index: number, count: number): number =>
  PAD.left + (count > 1 ? (index / (count - 1)) * PLOT_W : PLOT_W / 2);
const y = (value: number): number => PAD.top + (1 - value) * PLOT_H;

/** Soft blue confidence span behind each point. */
function ConfidenceSpan({ point, index, count }: { point: ScoreHistoryPoint; index: number; count: number }) {
  const cx = x(index, count);
  return (
    <line
      x1={cx}
      x2={cx}
      y1={y(point.ci_upper)}
      y2={y(point.ci_lower)}
      stroke={ECG_BLUE}
      strokeOpacity={0.14}
      strokeWidth={10}
      strokeLinecap="butt"
    />
  );
}

export function ScoreHistory({ history }: { history: ScoreHistoryPoint[] }) {
  const count = history.length;
  const last = history[count - 1];
  const trace = history.map((point, i) => `${x(i, count)},${y(point.score)}`).join(" ");

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="block w-full"
      role="img"
      aria-label={`Risk estimate evolving from ${Math.round(history[0].score * 100)}% to ${Math.round(last.score * 100)}% as information arrived; confidence interval narrowing`}
    >
      {/* Y gridlines with mono percent labels */}
      {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
        <g key={tick}>
          <line
            x1={PAD.left}
            x2={WIDTH - PAD.right}
            y1={y(tick)}
            y2={y(tick)}
            stroke="#d6d3d1"
            strokeWidth={tick === 0 || tick === 1 ? 1 : 0.5}
          />
          <text
            x={PAD.left - 6}
            y={y(tick) + 3.5}
            textAnchor="end"
            className="font-mono"
            fontSize="9"
            fill="#a8a29e"
          >
            {Math.round(tick * 100)}{tick === 1 ? "%" : ""}
          </text>
        </g>
      ))}

      {/* Confidence spans, then the score trace on top */}
      {history.map((point, i) => (
        <ConfidenceSpan key={point.label} point={point} index={i} count={count} />
      ))}
      <polyline
        points={trace}
        fill="none"
        stroke={ECG_BLUE}
        strokeWidth={1.5}
        strokeLinejoin="round"
        strokeLinecap="round"
      />

      {/* Points; the current estimate is the emphasized one */}
      {history.map((point, i) =>
        i === count - 1 ? (
          <circle key={point.label} cx={x(i, count)} cy={y(point.score)} r={3.5} fill={ECG_BLUE} />
        ) : (
          <circle
            key={point.label}
            cx={x(i, count)}
            cy={y(point.score)}
            r={2.5}
            fill="#ffffff"
            stroke={ECG_BLUE}
            strokeWidth={1.5}
          />
        ),
      )}

      {/* Current estimate annotated at the end of the trace */}
      <text
        x={x(count - 1, count)}
        y={y(last.score) - 10}
        textAnchor="end"
        className="font-mono"
        fontSize="11"
        fontWeight={600}
        fill={ECG_BLUE}
      >
        {Math.round(last.score * 100)}%
      </text>

      {/* Event labels under each point */}
      {history.map((point, i) => (
        <text
          key={point.label}
          x={x(i, count)}
          y={HEIGHT - 10}
          textAnchor={i === 0 ? "start" : i === count - 1 ? "end" : "middle"}
          className="font-mono"
          fontSize="9"
          fill="#78716c"
        >
          {point.label}
        </text>
      ))}
    </svg>
  );
}
