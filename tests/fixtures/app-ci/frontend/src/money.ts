export function dollars(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  return `${sign}$${(Math.abs(cents) / 100).toFixed(2)}`;
}

export function cents(text: string): number {
  const amount = Number(text.replace("$", ""));
  if (Number.isNaN(amount)) throw new Error("not an amount");
  return Math.round(amount * 100);
}
