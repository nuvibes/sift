/* SPDX-License-Identifier: AGPL-3.0-or-later */

import { size } from '$lib/library/facts';

export function counted(count: number): string {
	return count.toLocaleString();
}

export function filesSaid(count: number): string {
	return `${counted(count)} ${count === 1 ? 'file' : 'files'}`;
}

export function copiesSaid(count: number, copies: number): string {
	return copies > count ? `${counted(copies)} copies of ${filesSaid(count)}` : filesSaid(count);
}

export function withCopies(files: string, count: number, copies: number): string {
	if (copies <= count) return files;
	return `${copies === 2 ? 'both copies' : `all ${counted(copies)} copies`} of ${files}`;
}

export function peopleSaid(count: number): string {
	return count === 1 ? '1 Person' : `${count.toLocaleString()} People`;
}

export const COUNTS_SEPARATOR = ' \u2014 ';

export function joinCounts(...parts: string[]): string {
	return parts.filter((part) => part !== '').join(COUNTS_SEPARATOR);
}

export function picturesSaid(count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? 'picture' : 'pictures'}`;
}

export const SIZE_SEPARATOR = ' \u00b7 ';

export interface Sized {
	size_bytes?: number | null;
}

export function sizeOf(row: object): number | null {
	const said = (row as Sized).size_bytes;
	return typeof said === 'number' ? said : null;
}

export function withSize(said: string, count: number, bytes: number | null | undefined): string {
	if (count === 0 || typeof bytes !== 'number') return said;
	const written = size(bytes);
	return written === null ? said : `${said}${SIZE_SEPARATOR}${written}`;
}

export function filesSized(count: number, bytes: number | null | undefined): string {
	return withSize(filesSaid(count), count, bytes);
}

export function picturesSized(count: number, bytes: number | null | undefined): string {
	return withSize(picturesSaid(count), count, bytes);
}
