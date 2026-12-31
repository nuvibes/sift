// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Groups of guests: a named set of guests a thing is shared with at once. The server writes a
 * group's share out as each guest's own, so everything here is who is in a group and what the
 * group was given. Every route is an admin's.
 */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { place, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import {
	hasTask,
	panelOf,
	together,
	type Effect,
	type Grant,
	type Reading,
	type ShareTarget,
	type Standing
} from '$lib/library/sharing';

export type GuestGroup = components['schemas']['GroupResponse'];
export type GroupDetail = components['schemas']['GroupDetailResponse'];
export type GroupGrant = components['schemas']['GroupGrantResponse'];
export type GroupThing = components['schemas']['GroupThingResponse'];
export type GroupThings = components['schemas']['GroupThingsResponse'];
export type SharePanel = components['schemas']['SharePanel'];
type SharePanelNow = components['schemas']['SharePanelNow'];
type GroupMembersNow = components['schemas']['GroupMembersNow'];
type SelectionAnswer = components['schemas']['SelectionGrantStarted'];
type GroupGone = components['schemas']['GroupGone'];

/** The longest name a group may carry, as the server holds it. */
export const GROUP_NAME_MAX = 60;

export function fetchGroups(): Promise<GuestGroup[]> {
	return api.get<GuestGroup[]>('/sharing/groups');
}

export function fetchGroup(id: string): Promise<GroupDetail> {
	return api.get<GroupDetail>(`/sharing/groups/${encodeURIComponent(id)}`);
}

/** What a group was given, or who would lose what were it removed, a page at a time. */
export function fetchGroupThings(
	id: string,
	which: 'things' | 'losing',
	limit: number,
	offset: number
): Promise<GroupThings> {
	return api.get<GroupThings>(`/sharing/groups/${encodeURIComponent(id)}/${which}`, {
		query: { limit, offset }
	});
}

export function createGroup(name: string): Promise<GuestGroup> {
	return api.post<GuestGroup>('/sharing/groups', { body: { name } });
}

export function renameGroup(id: string, name: string): Promise<GroupDetail> {
	return api.put<GroupDetail>(`/sharing/groups/${encodeURIComponent(id)}`, { body: { name } });
}

export function removeGroup(id: string): Promise<GroupGone> {
	return api.del<GroupGone>(`/sharing/groups/${encodeURIComponent(id)}`);
}

/** Where a press that left many files to a task is followed. */
export function withTask(said: ToastPiece[]): ToastPiece[] {
	return [
		...said,
		{ text: '. ' },
		place('Activity', '/settings/tasks?show=now'),
		{ text: ' shows the task.' }
	];
}

/** A guest put in a group or taken out of one, each by its link. */
export function membershipSaid(
	verb: 'Added' | 'Removed',
	guest: { id: string; username: string },
	group: { id: string; name: string }
): ToastPiece[] {
	return [
		{ text: `${verb} ` },
		{ ...thing('login', guest.id, guest.username), href: '/settings/users#users.guests' },
		{ text: verb === 'Added' ? ' to ' : ' from ' },
		{ ...thing('guest_group', group.id, group.name), href: '/settings/users#users.groups' }
	];
}

export function addToGroup(id: string, userIds: string[]): Promise<GroupMembersNow> {
	return api.put<GroupMembersNow>(`/sharing/groups/${encodeURIComponent(id)}/members`, {
		body: { user_ids: userIds }
	});
}

export function takeOutOfGroup(id: string, userId: string): Promise<GroupMembersNow> {
	return api.del<GroupMembersNow>(
		`/sharing/groups/${encodeURIComponent(id)}/members/${encodeURIComponent(userId)}`
	);
}

/** The groups one thing is shared with or kept from. */
export async function fetchGroupGrants(target: ShareTarget): Promise<GroupGrant[]> {
	return (await panelOf(target)).groups;
}

function write(path: '/sharing/groups/grants' | '/sharing/groups/grants/revoke') {
	return (target: ShareTarget, groupId: string, effect: Effect) => {
		const body = { group_id: groupId, object_type: target.type, object_id: target.id, effect };
		return path.endsWith('revoke')
			? api.post<SharePanelNow>(path, { body })
			: api.put<SharePanelNow>(path, { body });
	};
}

const give = write('/sharing/groups/grants');
const takeBack = write('/sharing/groups/grants/revoke');

/** What one group holds on one thing, as one of the three words. */
function groupStandingOf(grants: GroupGrant[], groupId: string): Standing {
	const held = grants.filter((one) => one.group_id === groupId);
	if (held.some((one) => one.effect === 'restrict')) return 'restricted';
	return held.length > 0 ? 'shared' : 'private';
}

/** One answer about one group across everything the panel is open on. */
export function groupReadingOf(perTarget: GroupGrant[][], groupId: string): Reading {
	const words = perTarget.map((grants) => groupStandingOf(grants, groupId));
	const first = words[0] ?? 'private';
	return words.every((word) => word === first) ? first : 'mixed';
}

/** Make one group's standing on one thing what was asked for, and nothing else; whether a task
 * finishes it. */
export async function putGroup(
	target: ShareTarget,
	groupId: string,
	desired: Standing,
	current: GroupGrant[]
): Promise<boolean> {
	if (desired !== 'private') {
		return hasTask(await give(target, groupId, desired === 'shared' ? 'share' : 'restrict'));
	}
	let task = false;
	for (const one of current.filter((each) => each.group_id === groupId)) {
		task = hasTask(await takeBack(target, groupId, one.effect)) || task;
	}
	return task;
}

/** `putGroup` for a selection, sent together. `current` is what each target holds, in the same
 * order. */
export async function putGroupAll(
	targets: ShareTarget[],
	groupId: string,
	desired: Standing,
	current: GroupGrant[][]
): Promise<boolean> {
	if (desired !== 'private') {
		const effect: Effect = desired === 'shared' ? 'share' : 'restrict';
		return together(targets, (things) =>
			api.put<SelectionAnswer>('/sharing/groups/grants/selection', {
				body: { group_id: groupId, things, effect }
			})
		);
	}
	let task = false;
	for (const effect of ['share', 'restrict'] as const) {
		const holding = targets.filter((_, at) =>
			(current[at] ?? []).some((one) => one.group_id === groupId && one.effect === effect)
		);
		const sent = await together(holding, (things) =>
			api.post<SelectionAnswer>('/sharing/groups/grants/selection/revoke', {
				body: { group_id: groupId, things, effect }
			})
		);
		task = sent || task;
	}
	return task;
}

/** Whether a grant was made to the guest themselves, and not only by a group they are in. */
export function isDirect(grant: Grant): boolean {
	return (grant as Partial<Grant>).direct !== false;
}

/** The groups that give a guest this grant. */
export function throughOf(grant: Grant): { group_id: string; name: string }[] {
	return (grant as Partial<Grant>).through ?? [];
}

/** "3 guests", "1 guest". */
export function guestsSaid(count: number): string {
	return count === 1 ? '1 guest' : `${counted(count)} guests`;
}

/** The names of some groups as the end of a sentence: "Friends", "Friends and Family". */
export function groupsSaid(names: string[]): string {
	if (names.length <= 1) return names[0] ?? '';
	return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/** What removing a group takes away, as the confirmation says it: only what would be lost. */
export function removalSaid(group: Pick<GroupDetail, 'losing_guests' | 'losing_things'>): string {
	const kept = "This doesn't affect anything you shared with a guest directly.";
	if (group.losing_guests === 0) return `No guests lose access to anything. ${kept}`;
	const things =
		group.losing_things === 1 ? '1 shared thing' : `${counted(group.losing_things)} shared things`;
	const verb = group.losing_guests === 1 ? 'loses' : 'lose';
	return `${guestsSaid(group.losing_guests)} ${verb} access to ${things} immediately. ${kept}`;
}
