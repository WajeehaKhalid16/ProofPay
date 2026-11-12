// Small original line icons (16px grid). Decorative: always paired with a text label.
const PATHS = {
  overview: <><rect x="2" y="2" width="5" height="5" rx="1" /><rect x="9" y="2" width="5" height="5" rx="1" /><rect x="2" y="9" width="5" height="5" rx="1" /><rect x="9" y="9" width="5" height="5" rx="1" /></>,
  conversation: <path d="M2.5 4.5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H7l-3 2.5V10.5h-.5a1 1 0 0 1-1-1z" />,
  agreement: <><path d="M4 1.5h5.5L12.5 4.5v10h-8.5z" /><path d="M9.5 1.5v3h3" /><path d="M6 8h4.5M6 10.5h4.5" /></>,
  memory: <><ellipse cx="8" cy="4" rx="5" ry="2" /><path d="M3 4v4c0 1.1 2.2 2 5 2s5-.9 5-2V4" /><path d="M3 8v4c0 1.1 2.2 2 5 2s5-.9 5-2V8" /></>,
  payments: <><rect x="1.5" y="3.5" width="13" height="9" rx="1.5" /><path d="M1.5 6.5h13M4 10h3" /></>,
  audit: <><path d="M8 1.5l5 2v4c0 3.2-2.1 5.6-5 7-2.900-1.400-5-3.800-5-7v-4z" /><path d="M5.8 8l1.600 1.600L10.400 6.500" /></>,
  assistant: <><circle cx="8" cy="8" r="6" /><path d="M6.300 6.300a1.800 1.800 0 1 1 2.500 1.700c-.5.300-.8.700-.8 1.200" /><path d="M8 11.400v.1" /></>,
  check: <path d="M3.500 8.300l3 3 6-6.500" />,
  lock: <><rect x="3.500" y="7" width="9" height="7" rx="1.500" /><path d="M5.500 7V5a2.500 2.500 0 0 1 5 0v2" /></>,
  alert: <><path d="M8 2l6.500 11.500h-13z" /><path d="M8 6.500v3.500M8 12v.1" /></>,
  arrow: <path d="M3 8h10M9 4l4 4-4 4" />,
  signout: <><path d="M6.500 2.500h-3a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3" /><path d="M10 5l3 3-3 3M13 8H6" /></>,
  refresh: <><path d="M13.500 8a5.500 5.500 0 1 1-1.600-3.900" /><path d="M13.500 2.500v3h-3" /></>,
}

export default function Icon({ name, size = 16 }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {PATHS[name]}
    </svg>
  )
}
