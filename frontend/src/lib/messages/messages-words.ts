// SPDX-License-Identifier: AGPL-3.0-or-later
/* Every word the envelope and its panel put on screen; the sentences themselves are the server's. */

import type { IconName } from '$lib/design/icons';
import { counted } from '$lib/entity/entity-counts';

export const MESSAGES = {
	title: 'Messages',
	envelope: (unread: number) => (unread === 0 ? 'Messages' : `Messages, ${counted(unread)} unread`),
	readAll: 'Mark all as read',
	remove: 'Remove message',
	unread: 'Unread',
	showEach: 'Show each',
	none: 'You have no messages.',
	failed: "Sift couldn't read your messages.",
	again: 'Try again',
	notAnswered: "Sift couldn't answer that message. Try again.",
	noun: 'messages'
} as const;

/** The badge's number: past 99 it says 99+, as the envelope has room for three characters. */
export function badgeOf(unread: number): string {
	return unread > 99 ? '99+' : String(unread);
}

/** Each kind's glyph; one this build does not know wears the envelope's. */
const ICONS: Record<string, IconName> = {
	shared: 'group',
	added: 'add',
	invite_used: 'supervised_user_circle',
	outside_sign_in: 'language',
	swap_asked: 'swap_horiz',
	swap_approved: 'swap_horiz',
	swap_declined: 'swap_horiz',
	swap_waiting: 'swap_horiz'
};

export function iconOfKind(kind: string): IconName {
	return ICONS[kind] ?? 'mail';
}
