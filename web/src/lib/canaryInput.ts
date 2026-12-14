// Fixed synthetic probes isolate the layout from the perturbation being tested.
export function canaryInput(
  height: number,
  width: number,
  nhwc: boolean,
  variant: number,
) {
  const data = new Float32Array(height * width * 3);
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++)
      for (let c = 0; c < 3; c++) {
        const at = (column: number) =>
          ((column * 17 + y * 29 + c * 43) % 256) / 255;
        const base = at(x);
        let value = base;
        if (variant === 1) value = base * 0.72 + 0.12;
        if (variant === 2)
          value = base + (((x * 7 + y * 13 + c * 3) % 11) - 5) / 255;
        if (variant === 3)
          value =
            (at(Math.max(0, x - 1)) +
              2 * base +
              at(Math.min(width - 1, x + 1))) /
            4;
        const index = nhwc
          ? (y * width + x) * 3 + c
          : (c * height + y) * width + x;
        data[index] = Math.min(1, Math.max(0, value));
      }
  return data;
}
