export const tokenCount = (tokens?: number) => {
  if (tokens === undefined) return 'tokens not recorded';
  if (tokens < 1000) return `${tokens} tokens`;
  const thousands = Math.round(tokens / 1000);
  return thousands < 1000 ? `${thousands}k tokens` : `${(tokens / 1_000_000).toFixed(1)}M tokens`;
};

export const duration = (seconds?: number) => {
  if (seconds === undefined) return 'time not recorded';
  const whole = Math.round(seconds);
  if (whole < 60) return `${whole}s`;
  const minutes = Math.floor(whole / 60);
  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
};
