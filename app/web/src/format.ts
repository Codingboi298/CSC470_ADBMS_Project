const PLACE = { timeZone: "Asia/Karachi" } as const;

export const pkr = (value: number) => `PKR ${Math.round(value).toLocaleString("en-US")}`;
export function pkrShort(value: number): string {
  for (const [size, word] of [[1e9, "billion"], [1e6, "million"]] as const) if (Math.abs(value) >= size) return `PKR ${(value / size).toLocaleString("en-US", { maximumFractionDigits: value / size >= 100 ? 0 : 1 })} ${word}`;
  return pkr(value);
}
export const count = (value: number) => Math.round(value).toLocaleString("en-US");
export const temp = (value: number) => `${value.toFixed(1).replace("-", "−")} °C`;
export const range = (low: number, high: number) => `${String(low).replace("-", "−")} to ${String(high).replace("-", "−")} °C`;
export const kg = (value: number) => `${count(value)} kg`;
export const when = (value: string | null) => (value ? new Date(value).toLocaleString("en-GB", { ...PLACE, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
export const day = (value: string) => new Date(value).toLocaleDateString("en-GB", { ...PLACE, day: "numeric", month: "short", year: "numeric" });
export const clock = (value: string) => new Date(value).toLocaleTimeString("en-GB", { ...PLACE, hour: "2-digit", minute: "2-digit" });
export const month = (value: string) => new Date(value).toLocaleDateString("en-GB", { timeZone: "UTC", month: "short", year: "2-digit" });
export const today = () => new Date().toLocaleDateString("en-CA", PLACE);
export function duration(minutes: number): string {
  if (minutes < 60) return `${Math.round(minutes)} min`;
  const hours = Math.floor(minutes / 60);
  return `${hours} h ${Math.round(minutes - hours * 60)} min`;
}
export const words = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase().replaceAll("_", " ");
export const CARGO: Record<string, string> = { VACCINE: "Vaccines", PHARMA: "Medicine", DAIRY_MEAT: "Dairy and meat", CITRUS_MANGO: "Citrus and mango" };
