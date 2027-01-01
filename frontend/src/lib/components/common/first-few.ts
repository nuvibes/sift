export const FIRST_FEW = 5;

export function stepFrom(drawn: number): number {
	return Math.max(FIRST_FEW, drawn);
}
