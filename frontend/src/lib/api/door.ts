import type { components } from './schema';
import type { Viewer } from '$lib/shell/session.svelte';

type Schemas = components['schemas'];
export type CodesState = Schemas['CodesResponse'];
export type CodeOffer = Schemas['CodeOfferResponse'];
export type BackupCodes = Schemas['BackupCodesResponse'];
export type SignedIn = Schemas['SignedInResponse'];
export type FailedSignIns = Schemas['FailedSignInsResponse'];
export type Invite = Schemas['InviteResponse'];
export type InviteLook = Schemas['InviteLookResponse'];

export function mayChangeSignIn(viewer: Viewer | null | undefined): boolean {
	return viewer?.may_change_sign_in !== false;
}
