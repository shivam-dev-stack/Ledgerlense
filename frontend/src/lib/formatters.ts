export function formatCurrencyAmount(value: string, currency: string): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value);
  if (
    !match ||
    (match[3]?.length ?? 0) > 2 ||
    !/^[A-Z]{3}$/.test(currency)
  ) {
    return `${value} ${currency}`;
  }

  const [, sign, whole, rawFraction = ""] = match;
  const fraction = rawFraction.padEnd(2, "0");
  const amount = BigInt(`${sign}${whole}`);
  const formatter = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  });
  const parts = formatter.formatToParts(amount);
  let lastIntegerIndex = -1;
  parts.forEach((part, index) => {
    if (part.type === "integer") lastIntegerIndex = index;
  });
  const decimal =
    new Intl.NumberFormat(undefined)
      .formatToParts(1.1)
      .find((part) => part.type === "decimal")?.value ?? ".";

  return parts
    .map(
      (part, index) =>
        part.value +
        (index === lastIntegerIndex ? `${decimal}${fraction}` : ""),
    )
    .join("");
}
