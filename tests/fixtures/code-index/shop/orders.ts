import { formatLine } from "tiny-format";
import { priceOf, type Item } from "./index";

export function placeOrder(items: Item[]): string {
  const total = items.reduce((sum, item) => sum + priceOf(item), 0);
  return formatLine(`total ${total}`);
}
