export interface Item {
  name: string;
}

export function priceOf(item: Item): number {
  return round(item.name.length * 1.5);
}

function round(value: number): number {
  return Math.round(value);
}
