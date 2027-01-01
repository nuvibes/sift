import type { components } from '$lib/api/schema';
import type { IconName } from '$lib/design/icons';
import { facetValueIcon, madeIcon, madeLabel } from '$lib/components/shell/facet-labels';
import { iconOf, pageOf, type EntityKind } from '$lib/entity/related.svelte';
import { onRecord, span } from '$lib/shell/when';

export type HistoryEvent = Omit<components['schemas']['CoveredEvent'], 'detail'> & {
	detail: HistoryDetail[];
};

export type HistoryUndo = components['schemas']['UndoPoint'];

export type HistoryLink = components['schemas']['HistoryLink'] &
	Partial<Omit<components['schemas']['LedgerLink'], keyof components['schemas']['HistoryLink']>>;

export type HistoryDetail = Omit<components['schemas']['CoveredDetail'], 'entries'> & {
	entries: HistoryLink[];
};

export const BY_YOU = 'you';

const MARKS: Record<string, IconName> = {
	added: 'add',
	moved: 'drive_file_move',
	renamed: 'edit_square',
	undone: 'history',
	decided: 'inbox',
	named: 'person',
	tagged: 'shoppingmode',
	filed: 'public',
	enriched: 'inventory_2',
	asked: 'backlight_low',
	face_run: 'familiar_face_and_zone',
	confirmed: 'person_add',
	matched: 'familiar_face_and_zone',
	rejected: 'group_off',
	copied_from: 'file_copy',
	copied_into: 'file_copy',
	shared: 'group',
	watermark: 'position_bottom_right',
	downloaded: 'download',
	download_failed: 'link_off',
	ready: 'error_med',
	left_out: 'warning',
	face_off: 'hide_image',
	ruled_out: 'block',
	hidden: 'visibility_off',
	kept_mine: 'data_info_alert',
	taught: 'familiar_face_and_zone',
	removed: 'link_off',
	revealed: 'visibility',
	edited: 'edit',
	deleted: 'delete',
	merged: 'merge',
	kept_local: 'lock',
	allowed: 'public',
	scanned: 'document_scanner',
	saved: 'save',
	paused: 'pause',
	resumed: 'play_arrow',
	cookies_saved: 'cookie',
	cookies_replaced: 'cookie',
	cookies_forgotten: 'cookie',
	canceled: 'cancel',
	ran: 'event_repeat',
	pressed: 'play_arrow',
	song_named: 'music_note_2',
	swap_started: 'swap_horiz',
	swap_ended: 'swap_horiz',
	swap_waiting: 'swap_horiz',
	swap_port: 'swap_horiz',
	swap_undone: 'undo',
	swap_asked: 'swap_horiz',
	swap_withdrawn: 'undo',
	swap_declined: 'cancel',
	swap_put_back: 'undo',
	restored: 'settings_backup_restore',
	adopted: 'upload',
	wall_sent: 'connected_tv',
	kept_from_swaps: 'swap_horiz',
	allowed_in_swaps: 'swap_horiz',
	sharing_turned_on: 'lan',
	sharing_turned_off: 'lan',
	start_with_windows_on: 'autoplay',
	start_with_windows_off: 'autostop',
	firewall_opened: 'shield',
	storage_moved: 'drive_file_move',
	update_started: 'download',
	library_opened: 'photo_library',
	restarted: 'sync',
	signed_in_outside: 'public'
};

const COPY_MARKS: Record<string, IconName> = {
	trim: 'content_cut',
	clip: 'content_cut',
	gif: 'gif',
	compress: 'compress',
	crop: 'crop',
	rotate: 'rotate_right'
};

export function markOf(kind: string, via?: string | null, how?: string | null): IconName {
	const said = via ? madeIcon(via, how) : undefined;
	const did = how ? COPY_MARKS[how] : undefined;
	return said ?? did ?? MARKS[kind] ?? 'info';
}

export function markWords(
	event: Pick<HistoryEvent, 'via' | 'means' | 'actor'> & { how?: string | null }
): string {
	if (event.actor === BY_YOU) return event.means || 'You did this';
	if (event.via && facetValueIcon('enriched', event.via) !== undefined) {
		return madeLabel(event.via, event.how);
	}
	return event.means || "This version of Sift can't show this entry";
}

interface KindDrawing {
	page: (id: string) => string | null;
	mark: IconName;
	entity: EntityKind | null;
}

export const FAILED_KIND = 'failed';

const DRAWN: Record<string, KindDrawing> = {
	person: { page: (id) => pageOf('person', id), mark: iconOf('person'), entity: 'person' },
	site: { page: (id) => pageOf('site', id), mark: iconOf('site'), entity: 'site' },
	tag: { page: (id) => pageOf('tag', id), mark: iconOf('tag'), entity: 'tag' },
	collection: {
		page: (id) => pageOf('collection', id),
		mark: iconOf('collection'),
		entity: 'collection'
	},
	photo_set: {
		page: (id) => pageOf('photo_set', id),
		mark: iconOf('photo_set'),
		entity: 'photo_set'
	},
	song: { page: (id) => pageOf('song', id), mark: iconOf('song'), entity: 'song' },
	folder: {
		page: (id) => `/browse?in=${encodeURIComponent(id)}`,
		mark: 'folder',
		entity: null
	},
	asset: { page: (id) => `/asset/${id}`, mark: 'article', entity: null },
	face_pile: {
		page: (id) => `/organize/faces-to-name/${id}`,
		mark: 'familiar_face_and_zone',
		entity: null
	},
	username: {
		page: (id) => `/browse?username=${encodeURIComponent(id)}`,
		mark: 'alternate_email',
		entity: null
	},
	files: { page: () => null, mark: 'article', entity: null },
	field: { page: () => null, mark: 'edit', entity: null },
	faces: { page: () => null, mark: 'familiar_face_and_zone', entity: null },
	download: {
		page: (id) => `/downloads?row=${encodeURIComponent(id)}`,
		mark: 'download',
		entity: null
	},
	login: { page: () => null, mark: 'group', entity: null },
	guest_group: { page: () => null, mark: 'group', entity: null },
	[FAILED_KIND]: { page: () => null, mark: 'warning', entity: null }
};

export function hrefOf(link: HistoryLink): string | null {
	return link.href ?? DRAWN[link.kind]?.page(link.id) ?? null;
}

export function markOfLinkKind(kind: string): IconName | null {
	return DRAWN[kind]?.mark ?? null;
}

export function entityKindOf(kind: string): EntityKind | null {
	return DRAWN[kind]?.entity ?? null;
}

export type HistoryPiece = components['schemas']['HistoryPiece'];

export function hrefOfPiece(piece: HistoryPiece, own?: Own): string | null {
	if (piece.gone) return null;
	if (own && piece.kind === own.kind && piece.id === own.id) return null;
	if (piece.kind === null) return piece.href ?? null;
	return piece.href ?? DRAWN[piece.kind]?.page(piece.id ?? '') ?? null;
}

export type Own = { readonly kind: string; readonly id: string };

export function whenText(at: number | null, now?: number): string {
	if (at === null) return 'Before Sift recorded dates';
	return onRecord(at, { now });
}

export function sinceOf(event: HistoryEvent): number | null {
	return typeof event.since === 'number' ? event.since : null;
}

export function spanText(at: number | null, since: number | null, now?: number): string {
	if (at === null || since === null || since >= at) return whenText(at, now);
	return span(since, at, now);
}
