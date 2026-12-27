export const tokenCount = (tokens?: number) => {
  if (tokens === undefined) return 'tokens not recorded';
  return tokens < 1000 ? `${tokens} tokens` : `${Math.round(tokens / 1000)}k tokens`;
};

export const runTime = (seconds?: number) => {
  if (seconds === undefined) return 'time not recorded';
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
};
