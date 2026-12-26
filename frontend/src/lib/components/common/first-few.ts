/** How many rows of a long list are drawn at first: one number for every list. */
export const FIRST_FEW = 5;

/** How many rows the next press opens where `drawn` are: as many again, never fewer than the first few. */
export function stepFrom(drawn: number): number {
	return Math.max(FIRST_FEW, drawn);
}
