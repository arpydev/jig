import { currency } from "@app/config";

export function label(amount: number): string {
  return `${amount} ${currency}`;
}
