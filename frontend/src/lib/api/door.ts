import type { components } from './schema';
import type { Viewer } from '$lib/shell/session.svelte';

/* What the sign-in routes about codes, devices and invites answer with. */

type Schemas = components['schemas'];
export type CodesState = Schemas['CodesResponse'];
export type CodeOffer = Schemas['CodeOfferResponse'];
export type BackupCodes = Schemas['BackupCodesResponse'];
/** `kind` is the server's word for the window it was opened in (`kernel/client.py`). */
export type SignedIn = Schemas['SignedInResponse'];
export type FailedSignIns = Schemas['FailedSignInsResponse'];
export type Invite = Schemas['InviteResponse'];
export type InviteLook = Schemas['InviteLookResponse'];

/** Whether this viewer looks after their own sign-in; an admin always does. */
export function mayChangeSignIn(viewer: Viewer | null | undefined): boolean {
	return viewer?.may_change_sign_in !== false;
}
