"""The Split look for pages that Dailies writes to a file. They load nothing, so the style goes inside."""

FONT = "'Schibsted Grotesk',system-ui,sans-serif"

TOKENS = (
    ":root{color-scheme:light dark;"
    "--past:light-dark(#f5c4ce,#5d1127);--past-ink:light-dark(#3d0716,#fff1f3);"
    "--past-muted:light-dark(#74293c,#f2c0ca);--page:light-dark(#fffafa,#130b0d);"
    "--ink:light-dark(#2c0a12,#fdeef0);--muted:light-dark(#74434e,#cfa3ac);"
    "--bar:light-dark(#a8405b,#d8788f);--rule:light-dark(#f6e3e6,#33191f);"
    "--outline:light-dark(#b04a60,#d4647d)}"
)

# A header in the past color from edge to edge, then thin lines between rows. No boxes in boxes.
PAGE = (
    TOKENS
    + "*{box-sizing:border-box}"
    + f"body{{margin:0;background:var(--page);color:var(--ink);font:16px/1.5 {FONT};overflow-wrap:anywhere}}"
    + "body>header{background:var(--past);color:var(--past-ink);"
    "padding:20px max(20px,calc(50% - 430px)) 24px;-webkit-print-color-adjust:exact;print-color-adjust:exact}"
    "body>header p,body>header small{color:var(--past-muted)}"
    "main{max-width:900px;margin:auto;padding:8px 20px 40px}"
    "h1{font-size:clamp(28px,5vw,44px);line-height:1.05;letter-spacing:-.02em;margin:12px 0 4px}"
    "h2{font-size:20px;line-height:1.2;margin:24px 0 8px}p{margin:4px 0 12px}"
    "p,small{color:var(--muted)}b,strong{font-variant-numeric:tabular-nums}"
    "ul{list-style:none;margin:0;padding:0}li{border-top:1px solid var(--rule);padding:8px 0}"
    "progress{display:block;width:100%;height:12px;accent-color:var(--bar)}"
    "footer{border-top:1px solid var(--rule);margin-top:32px;padding-top:12px;color:var(--muted);font-size:14px}"
    "@media print{:root{color-scheme:light}li,section,article{break-inside:avoid}}"
)
