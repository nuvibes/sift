// SPDX-License-Identifier: AGPL-3.0-or-later

import { getContext, setContext } from 'svelte';

const PATH_ROOT = 'Settings';

const PATH_JOIN = ' > ';

export interface Place {
	trail: () => string[];
	group?: () => string | undefined;
}

const PLACE = Symbol('settings-place');

export function pathOf(crumbs: readonly (string | undefined)[]): string {
	const said = crumbs.map((crumb) => crumb?.trim() ?? '').filter(Boolean);
	return [PATH_ROOT, ...said].join(PATH_JOIN);
}

export function crumbsOf(text: string): string[] | null {
	const bare = text.trim().replace(/^[`'"]+|[`'"]+$/g, '');
	if (!/[>\u203a]/.test(bare)) return null;
	const crumbs = bare
		.split(/[>\u203a]/)
		.map((crumb) => crumb.trim())
		.filter(Boolean);
	if (crumbs[0]?.toLowerCase() === PATH_ROOT.toLowerCase()) {
		return crumbs.length < 2 ? null : crumbs.slice(1);
	}
	return crumbs.length < 2 ? null : crumbs;
}

export function placeHere(): Place | undefined {
	return getContext<Place | undefined>(PLACE);
}

export function sectionPlace(label: () => string): void {
	setContext<Place>(PLACE, { trail: () => [label()] });
}

export function pagePlace(crumbs: () => (string | undefined)[]): void {
	const above = placeHere();
	setContext<Place>(PLACE, {
		trail: () => [...(above ? full(above) : []), ...crumbs().filter(isSaid)]
	});
}

export function groupPlace(heading: () => string | undefined): void {
	const above = placeHere();
	if (!above) return;
	setContext<Place>(PLACE, { trail: () => full(above), group: heading });
}

export function noPlace(): void {
	setContext<Place | undefined>(PLACE, undefined);
}

export function rowPath(place: Place, name: string): string {
	return pathOf([...full(place), name]);
}

export function headingPath(place: Place, name: string): string {
	return pathOf([...place.trail(), name]);
}

export function pagePath(place: Place): string {
	return pathOf(place.trail());
}

function full(place: Place): string[] {
	const group = place.group?.();
	return group ? [...place.trail(), group] : place.trail();
}

function isSaid(crumb: string | undefined): crumb is string {
	return Boolean(crumb?.trim());
}
