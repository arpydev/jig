import { placeOrder } from "./orders";

export function main(): string {
  return placeOrder([{ name: "pen" }]);
}
