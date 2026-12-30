/* One set of line icons, drawn on a 24px grid. They are decoration: the words beside them carry the meaning. */
const paths = {
  send: "M7 17 17 7M8 7h9v9",
  receive: "M17 7 7 17M16 17H7V8",
  bank: "M4 10h16L12 4 4 10ZM6 10v7M10 10v7M14 10v7M18 10v7M4 20h16",
  guide: "M12 7v13M12 7c-2-2-5-2.5-8-2.5V17c3 0 6 .5 8 3 2-2.5 5-3 8-3V4.500c-3 0-6 .5-8 2.500Z",
  switch: "M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4",
  check: "m5 12.5 4.5 4.500L19 7.5",
  close: "M6 6l12 12M18 6 6 18",
  alert: "M12 6.500v7M12 17.500v.01",
  question: "M8.5 9a3.5 3.5 0 1 1 5 3.200c-1 .5-1.5 1.2-1.5 2.300M12 18v.01",
  warning: "M12 4 2.5 20h19L12 4ZM12 10v4.500M12 17.200v.01",
  waiting: "M12 7v5l3.5 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  returned: "M9 5 4 10l5 5M4 10h10a5.5 5.5 0 0 1 0 11h-3",
  rules: "M12 3 5 6v5.500c0 4.5 3 7.8 7 9.5 4-1.7 7-5 7-9.500V6l-7-3ZM9 12l2.2 2.200L15.2 10",
  rupee: "M7 5h10M7 9.500h10M9 5c6.5 0 6.5 9 0 9H7l7 6",
  scan: "M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M8 8h3v3H8zM13.5 8H16v3h-2.500zM8 13.500h3V16H8zM14 14h2v2h-2z",
  camera: "M4 8h3.500L9 5.500h6L16.5 8H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1ZM15.5 13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Z",
  photo: "M5 4h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1ZM4 16l4.5-4.500L13 16l2.5-2.500L20 18M15.5 9v.01",
  search: "M16 10.500a5.5 5.5 0 1 1-11 0 5.5 5.5 0 0 1 11 0ZM14.5 14.5 20 20",
  speaker: "M4 9.500v5h3.500L12 18.500v-13L7.5 9.500H4ZM15.5 9a4 4 0 0 1 0 6M18 6.500a8 8 0 0 1 0 11",
  quiet: "M4 9.500v5h3.500L12 18.500v-13L7.5 9.500H4ZM16 10l4.5 4.500M20.5 10 16 14.5",
  print: "M7 9V4h10v5M7 17H5a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-2M7 14h10v6H7z",
  offline: "M3 3l18 18M5 12.500a10 10 0 0 1 4.5-2.600M8.5 16a5 5 0 0 1 7 0M14.5 10a10 10 0 0 1 4.5 2.500M12 19.500v.01M2 9a14 14 0 0 1 4.5-3M11 5a14 14 0 0 1 11 4",
  target: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM16.5 12a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0ZM12 12v.01",
  flag: "M6 21V4M6 5h11l-2.5 4L17 13H6",
  phone: "M6 4h3l1.5 4.500L8.5 10a12 12 0 0 0 5.5 5.500l1.5-2L20 15v3a2 2 0 0 1-2 2C10.5 20 4 13.5 4 6a2 2 0 0 1 2-2Z",
  clock: "M20 13.5a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM12 9v4.5l2.5 2M5 3 2.5 5.5M19 3l2.5 2.5",
  lock: "M6 11h12a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1ZM8 11V8a4 4 0 0 1 8 0v3",
  next: "M5 12h14M13 6l6 6-6 6",
};

export function Icon({ name, size = "1.25em" }) {
  return <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false"><path d={paths[name]} /></svg>;
}
