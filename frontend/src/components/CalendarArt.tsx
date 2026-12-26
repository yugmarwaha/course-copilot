// Calendar silhouette for the empty schedule, with the current local date.
export function CalendarArt() {
  return (
    <svg
      className="calendar-art"
      aria-hidden="true"
      viewBox="0 0 156 92"
      fill="none"
    >
      <g stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
        <path
          opacity=".44"
          d="M16 75H140M12 75h-3m138 0h3M26 28v8m-4-4h8m96-18v10m-5-5h10M24 54h1m108-12h1"
        />
        <g transform="rotate(-9 75 46)">
          <rect
            x="45"
            y="16"
            width="63"
            height="60"
            rx="9"
            fill="var(--wash)"
          />
          <path d="M45 33h63" />
        </g>
        <g transform="rotate(6 80 47)">
          <rect
            x="51"
            y="17"
            width="63"
            height="60"
            rx="9"
            fill="var(--surface)"
          />
          <path
            d="M51 35h63v-9a9 9 0 0 0-9-9H60a9 9 0 0 0-9 9z"
            fill="var(--wash)"
          />
          <path d="M65 12v11m35-11v11" strokeWidth="3.5" />
          <text
            x="82"
            y="65"
            fill="var(--ink)"
            stroke="none"
            textAnchor="middle"
            fontSize="27"
            fontWeight="700"
          >
            {new Date().getDate()}
          </text>
        </g>
        <circle
          cx="111"
          cy="69"
          r="13"
          fill="var(--tone)"
          stroke="var(--surface)"
          strokeWidth="3"
        />
        <path
          d="m106 69 3.5 3.5 6.5-7"
          stroke="white"
          strokeWidth="2.2"
          strokeLinejoin="round"
        />
      </g>
    </svg>
  );
}
