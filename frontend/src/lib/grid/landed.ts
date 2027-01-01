// SPDX-License-Identifier: AGPL-3.0-or-later

import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Choice } from '$lib/components/common/PickDialog.svelte';
import { counted } from '$lib/entity/entity-counts';
import { libraryChanges } from '$lib/library/changes.svelte';
import type { FilesAdded } from '$lib/library/files-added';
import { decided } from '$lib/organize/organize.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export type LandedKind = 'tag' | 'collection' | 'person' | 'site' | 'photo_set' | 'song';

const LANDED: Record<
	LandedKind,
	{
		wall: string;
		lead: string;
		many: string;
		already: string;
	}
> = {
	tag: {
		wall: '/tags',
		lead: 'tagged',
		many: 'tagged with',
		already: 'Already tagged'
	},
	collection: {
		wall: '/collections',
		lead: 'added to the Collection',
		many: 'added to the Collections',
		already: 'Already in the Collection'
	},
	person: {
		wall: '/people',
		lead: 'added to',
		many: 'added to',
		already: 'Already on'
	},
	site: {
		wall: '/sites',
		lead: 'added to the Site',
		many: 'added to the Sites',
		already: 'Already in the Site'
	},
	photo_set: {
		wall: '/photo-sets',
		lead: 'added to the Photo Set',
		many: 'added to the Photo Sets',
		already: 'Already in the Photo Set'
	},
	song: {
		wall: '/songs',
		lead: 'added to the Song',
		many: 'added to the Song',
		already: 'Already has this Song'
	}
};

function linksTo(
	wall: string,
	kind: LandedKind,
	chosen: readonly Choice[]
): (string | ToastPiece)[] {
	const links = chosen.map((one) => ({
		text: one.name,
		kind,
		id: one.id,
		href: `${wall}/${encodeURIComponent(one.id)}`
	}));
	if (links.length <= 3)
		return links.flatMap((link, at) =>
			at === 0 ? [link] : [at === links.length - 1 ? ' and ' : ', ', link]
		);
	const [first, second, third, ...rest] = links;
	const opened = rest.flatMap((link, at) => [
		{ text: at === rest.length - 1 ? ' and ' : ', ' },
		link
	]);
	const more = { text: `${counted(rest.length)} more`, lead: ' and ', rest: opened };
	return [first, ', ', second, ', ', third, more];
}

export interface Landed extends FilesAdded {
	decision_ids?: readonly string[];
	undone?: () => void;
}

export function announceLanded(
	ids: string[],
	chosen: readonly Choice[],
	kind: LandedKind,
	done: Landed,
	nameOf: (id: string) => string | null
): void {
	const one = LANDED[kind];
	if (done.changed === 0) {
		if (done.skipped < ids.length)
			toasts.show([`${one.already} `, ...linksTo(one.wall, kind, chosen)], { tone: 'success' });
		return;
	}
	const landed = Math.min(done.changed, ids.length - done.skipped);
	const single = landed === 1;
	const name = single && ids.length === 1 ? nameOf(ids[0]) : null;
	const which = name ? { id: ids[0], name } : single && ids.length > 1 ? done.only : null;
	const several = ids.length === 1 ? 'The file' : 'One file';
	const files = single ? several : `${counted(landed)} files`;
	const does = ` ${single ? 'was' : 'were'} ${chosen.length === 1 ? one.lead : one.many} `;
	const said = [
		...(which ? [thing('asset', which.id, which.name), does] : [files + does]),
		...linksTo(one.wall, kind, chosen)
	];
	const receipts = done.decision_ids ?? [];
	if (receipts.length === 0) {
		toasts.show(said, { tone: 'success' });
		return;
	}
	decided(said, receipts, {
		after: () => {
			libraryChanges.changed();
			done.undone?.();
		}
	});
}
