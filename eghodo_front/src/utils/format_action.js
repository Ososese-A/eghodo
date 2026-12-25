const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const TIME = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export const asDay = (value) => (value ? DAY.format(new Date(value)) : "");
export const asTime = (value) => (value ? TIME.format(new Date(value)) : "");
export const asMoney = (amount) => `₦${amount.toLocaleString("en-NG")}`;
export const asPart = (value) => `${Math.round(value * 100)}%`;
export const asArea = (value) => `${value.toFixed(1)} m²`;
export const asSize = (room) => `${room.length.toFixed(2)} × ${room.width.toFixed(2)} m`;
export const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
