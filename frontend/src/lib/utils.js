export function cn(...parts) {
  return parts.filter(Boolean).join(" ");
}

export function formatRelativeTime(input) {
  if (!input) return "Just now";
  const value = new Date(input);
  if (Number.isNaN(value.getTime())) return "Just now";

  const deltaMs = Date.now() - value.getTime();
  const deltaMinutes = Math.round(deltaMs / 60000);

  if (deltaMinutes <= 1) return "Just now";
  if (deltaMinutes < 60) return `${deltaMinutes}m ago`;

  const deltaHours = Math.round(deltaMinutes / 60);
  if (deltaHours < 24) return `${deltaHours}h ago`;

  return value.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export function slugTitle(text) {
  if (!text) return "New conversation";
  return text.length > 48 ? `${text.slice(0, 45)}...` : text;
}
