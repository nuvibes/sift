let told = 0;

export function toldOfAChange(): void {
	told += 1;
}

export function toldSoFar(): number {
	return told;
}
