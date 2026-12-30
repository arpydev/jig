const STORED = 'jig-action-key';

export const takeKey = () => {
  const given = /^#key=([0-9a-f]{32})$/.exec(location.hash)?.[1];
  if (!given) return;
  localStorage.setItem(STORED, given);
  history.replaceState(history.state, '', location.pathname + location.search);
};

export const actionKey = () => localStorage.getItem(STORED) ?? '';
