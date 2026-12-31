export interface Item {
  name: string;
  cents: number;
  count: number;
}

export function total(items: Item[]): number {
  return items.reduce((sum, item) => sum + item.cents * item.count, 0);
}

export function missing(items: Item[]): string[] {
  return items.filter((item) => item.count === 0).map((item) => item.name);
}
