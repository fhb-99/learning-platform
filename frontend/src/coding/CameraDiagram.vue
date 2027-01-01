<template>
  <svg viewBox="0 0 376 172" aria-hidden="true" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <defs>
      <pattern id="wb-dots" width="14" height="14" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#4f8f79" opacity=".28" /></pattern>
      <linearGradient id="wb-panel" x1="0" y1="0" x2="1" y2=".8">
        <stop stop-color="#327f67" /><stop offset="1" stop-color="#125340" />
      </linearGradient>
      <g id="wb-camera" stroke="#25705b" stroke-width="1.8">
        <rect width="49" height="36" rx="8" fill="#fefffc" />
        <path d="m49 14 12-7v22l-12-7z" fill="#c9e5d9" /><circle cx="14" cy="12" r="3" fill="#277b64" />
        <path d="M12 26h14m5 0h5" opacity=".65" />
      </g>
      <g id="wb-frame" stroke="#2b7664" stroke-width="1.6">
        <rect width="126" height="82" rx="10" fill="#fafffc" />
        <path d="M9 10h108v62H9z" fill="#c9e6d7" stroke="none" />
      </g>
    </defs>
    <rect x="12" y="2" width="350" height="167" fill="url(#wb-dots)" />
    <circle cx="224" cy="86" r="82" fill="#b4dbc5" opacity=".32" />
    <g stroke="#408c73" stroke-width="1.5">
      <path d="M94 48h15q12 0 12 12v14q0 12 12 12h54M94 128h15q12 0 12-12V98q0-12 12-12" stroke-dasharray="4 5" />
      <circle cx="121" cy="86" r="4.5" fill="#f6fbf8" />
    </g>
    <use href="#wb-camera" x="30" y="30" /><use href="#wb-camera" x="30" y="110" />
    <g transform="translate(151 54) rotate(-8 80 35)">
      <use href="#wb-frame" x="2" y="5" /><use href="#wb-frame" x="21" y="-7" />
      <rect x="41" y="-19" width="126" height="82" rx="10" fill="url(#wb-panel)" />
      <path d="M50-6h108v56H50z" fill="#e3f2e9" />
      <path d="m50 34 27-24 42 40H50" fill="#7ab49c" />
      <path d="m93 50 36-35 29 23v12" fill="#489276" />
      <circle cx="110" cy="9" r="7" fill="#e2b854" />
      <path d="M51-12h106M51 56h106" stroke="#cde7d9" stroke-dasharray="5 7" stroke-width="3" />
    </g>
    <rect x="283" y="99" width="60" height="42" rx="10" fill="#fffdf9" stroke="#468c73" stroke-width="1.7" />
    <path d="m304 114-7 6 7 6m18-12 7 6-7 6m-6-16-6 20" stroke="#216a55" stroke-width="2.7" />
    <path d="M148 25v12m-6-6h12m182 27v10m-5-5h10" stroke="#4d9079" stroke-width="1.7" />
  </svg>
</template>
