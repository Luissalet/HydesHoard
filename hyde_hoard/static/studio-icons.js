// Static artwork shared by the session rail and audio transport.
const paths = {
  call: "M5 5h8q3 0 3 3v8q0 3-3 3H5q-3 0-3-3V8q0-3 3-3ZM16 10l6-3v10l-6-3",
  profile: "M3 19a6 6 0 0 1 12 0M12.5 8A3.5 3.5 0 1 1 5.5 8a3.5 3.5 0 0 1 7 0ZM16 7q4 3 0 6M19 4q6 6 0 12",
  read: "M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
  dialogue: "M6 4h9q2 0 2 2v6q0 2-2 2H8l-5 4V7q0-3 3-3ZM11 18h6l4 3V10",
  face: "M3 8V5q0-2 2-2h3m8 0h3q2 0 2 2v3M3 16v3q0 2 2 2h3m8 0h3q2 0 2-2v-3M8 9v1m8-1v1M8 15q4 4 8 0",
  prosody: "M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-9v4",
  takes: "M3 7h18v12q0 2-2 2H5q-2 0-2-2ZM6 3h12M10 11l5 3-5 3z",
  learn: "M3 3v17h18M7 15l5-6 4 3 5-7m-5 0h5v5",
  plus: "M5 12h14M12 5v14",
  down: "m6 9 6 6 6-6",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  skip: "M4 10a8 8 0 0 1 14-3l2 3m0-6v6h-6m6 4a8 8 0 0 1-14 3l-2-3m0 6v-6h6",
  play: "M7 4l13 8-13 8z",
  pause: "M6 5h3v14H6zM15 5h3v14h-3z",
  muted: "M3 9h4l5-4v14l-5-4H3zM16 9l6 6m-6 0 6-6",
  expand: "M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5",
  controls: "M3 7h3m5 0h10M3 17h10m5 0h3M6 5h5v4H6zM13 15h5v4h-5z",
  volume: "M3 9h4l5-4v14l-5-4H3zM16 8q4 4 0 8m3-11q6 7 0 14",
  chat: "M5 5h14q2 0 2 2v8q0 2-2 2h-8l-5 4v-4H5q-2 0-2-2V7q0-2 2-2Z",
  theme: "M12 3a9 9 0 1 0 0 18zM12 3a9 9 0 0 1 0 18",
  back: "M9 7 4 12l5 5M4 12h11q5 0 5 5",
  close: "m6 6 12 12M18 6 6 18",
  dots: "M5 12h.01M12 12h.01M19 12h.01",
  bigger: "M3 19 8 6l5 13M5 15h6M18 9v7m-3.500-3.500h7",
  smaller: "M3 19 8 6l5 13M5 15h6M14.500 12.500h7",
  mirror: "M12 4v16M9 7l-6 10h6zM15 7l6 10h-6z",
  stack: "M3 6h12M3 12h9M3 18h11m2-6h6m-3-3v6",
};

export function icon(name) {
  return `<svg class="st-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}
