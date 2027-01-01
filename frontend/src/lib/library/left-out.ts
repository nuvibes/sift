// SPDX-License-Identifier: AGPL-3.0-or-later

const LEFT_OUT_FIELD = 'left_out';

export function leftOutWall(product: string): string {
	return `/browse?${new URLSearchParams({ [LEFT_OUT_FIELD]: product })}`;
}

export function asksWhyLeftOut(query: Readonly<Record<string, string>>): boolean {
	const value = query[LEFT_OUT_FIELD];
	if (!value) return false;
	return !value.startsWith('-');
}
