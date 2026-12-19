import React from 'react';

const HUES = 6;

/** The same name always gets the same colour. */
export function hueOf(text) {
  let sum = 0;
  for (const char of String(text)) sum = (sum * 31 + char.codePointAt(0)) % 9973;
  return sum % HUES;
}

/** A coloured tile that tells rows apart at a glance: an icon, or the name's initial. */
export default function Avatar({ name, seed = name, Icon = null }) {
  return (
    <span className={`avatar hue-${hueOf(seed)}`} aria-hidden="true">
      {Icon ? <Icon size={20} /> : (String(name).trim()[0] || '?').toUpperCase()}
    </span>
  );
}
