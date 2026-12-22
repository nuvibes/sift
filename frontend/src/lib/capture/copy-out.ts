/* Getting a file back out of Sift: `dragOut` drags the file into another application (desktop
 * only, inside a real drag gesture); `copyOut` is what a menu does, copying a still where the
 * clipboard exists and downloading otherwise. Never a link posted anywhere. */

import { counted } from '$lib/entity/entity-counts';
import { bridge, type DragOutcome, type DragProgress } from '$lib/bridge';
import { toasts, type ToastProgress } from '$lib/shell/toasts.svelte';
import { filesNamed, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { vaultPrompt } from '$lib/shell/vault.svelte';
import { session } from '$lib/shell/session.svelte';
import { fetchInSession } from '$lib/api/client';
import { canCopyPicture, copyPicture } from '$lib/shell/clipboard';
import { shutter } from './shutter';
import type { components } from '$lib/api/schema';

export interface Copyable {
	id: string;
	kind: 'image' | 'gif' | 'video';
	/** Where the app can fetch the file itself, for the browser fallback. */
	src: string;
	filename: string;
}

/* How this asset leaves through a menu. Never a native drag: an OS drag runs inside the mouse
 * gesture, so one started by a click would drop immediately. */
export function copyOutAction(kind: Copyable['kind']): 'copy' | 'download' {
	return kind === 'image' && canCopyPicture() ? 'copy' : 'download';
}

export async function copyOut(asset: Copyable): Promise<void> {
	if (asset.kind === 'image' && canCopyPicture()) {
		const copied = await copyImageToClipboard(asset.src);
		// Refused is said already, and a download would only be refused the same way.
		if (copied !== 'failed') return;
		await download(asset, NOT_COPIED);
		return;
	}
	await download(asset);
}

/* Whether an OS drag started here is still in the air: Windows keeps delivering it to this page
 * as `Files`, which would raise "Drop to add" over the clip being sent. `dragend` never comes for
 * a native drag, so this is raised and lowered around `startDrag` alone. */
let nativeDragInFlight = false;

export function draggingOut(): boolean {
	return nativeDragInFlight;
}

export function dragOut(event: DragEvent, asset: { id: string; filename: string }): boolean {
	/* A guest while Guests can save files is off: the server refuses the file, so no drag starts
	 * that could only end in that refusal. */
	if (!session.canSave) return false;
	if (!bridge.canNativeDrag()) return false;
	event.preventDefault();
	nativeDragInFlight = true;
	void prepareOrDrag(asset);
	return true;
}

async function prepareOrDrag(asset: { id: string; filename: string }): Promise<void> {
	let announced: number | null = null;
	const stopWatching = bridge.onDragProgress((progress: DragProgress) => {
		if (progress.assetId !== asset.id) return;
		/* Created on the first progress report, so a file already here shows nothing. A null
		 * total draws a sweep rather than a bar that has not moved. */
		const bar: ToastProgress = {
			value: progress.total === null ? null : progress.received,
			max: progress.total ?? 0
		};
		if (announced === null) {
			const named = thing('asset', asset.id, asset.filename);
			announced = toasts.show(['Getting ', named, ' ready to drag\u2026'], { progress: bar });
			return;
		}
		toasts.advance(announced, bar);
	});

	try {
		const outcome: DragOutcome = await bridge.startDrag(asset.id);
		if (outcome === 'dragged') {
			/* A download still running into the receiving application: left to finish. */
			return;
		}
		await announceFailure(asset.filename, announced, asset.id);
	} catch {
		/* The shell threw (a drag addon missing after an upgrade): said as a refusal is, since the
		 * caller's `void` would leave it unhandled. */
		await announceFailure(asset.filename, announced, asset.id);
	} finally {
		stopWatching();
		/* Lowered here, the one place that knows the gesture is over. */
		nativeDragInFlight = false;
	}
}

/**
 * Say "it did not go" once for both callers, settling the toast. A 403 is asked of `/local-file`,
 * the route the drag used; every other reason by HEAD.
 */
async function announceFailure(
	filename: string,
	announced: number | null,
	id: string
): Promise<void> {
	const refused = await dragRefusal(id);
	if (refused !== undefined) {
		if (announced !== null) toasts.dismiss(announced);
		announceForbidden(refused);
		return;
	}
	const why = await isThere(`/api/assets/${id}/save-to-device`);
	if (why === 'locked') {
		if (announced !== null) toasts.dismiss(announced);
		announceUnreachable({ id, name: filename }, why);
		return;
	}
	const failed = ["Sift couldn't get ", thing('asset', id, filename)];
	if (announced === null) toasts.show(failed, { tone: 'error' });
	else toasts.settle(announced, failed, 'error');
}

function copyableKind(mediaType: string): Copyable['kind'] {
	if (mediaType === 'video') return 'video';
	if (mediaType === 'gif') return 'gif';
	return 'image';
}

/** A menu label saying what the action will do in this shell; a selection is always a download. */
export function saveActionLabel(mediaType: string, count = 1): string {
	// Grouped like the selection bar above it ("1,000 files selected"), never a bare 1000.
	if (count > 1) return `Save ${count.toLocaleString()} to device`;
	return copyOutAction(copyableKind(mediaType)) === 'copy' ? 'Copy image' : 'Save to device';
}

export function saveActionIcon(mediaType: string, count = 1): 'content_copy' | 'download' {
	if (count > 1) return 'download';
	return copyOutAction(copyableKind(mediaType)) === 'copy' ? 'content_copy' : 'download';
}

/**
 * Take one asset out of Sift: a still is copied as image bytes where the clipboard allows,
 * anything else downloaded. Both from `/outgoing`, never `/stream`, so no location travels.
 */
export async function saveAsset(
	asset: Pick<components['schemas']['AssetSummary'], 'id' | 'media_type' | 'original_filename'>
): Promise<void> {
	const kind = copyableKind(asset.media_type);
	const copyable = kind === 'image' && canCopyPicture();
	const src = copyable
		? `/api/assets/${asset.id}/outgoing`
		: `/api/assets/${asset.id}/save-to-device`;
	await copyOut({ id: asset.id, kind, src, filename: asset.original_filename ?? asset.id });
}

/** Put one file on this device, never the clipboard: Save must not copy a photograph. */
export async function saveToDevice(
	asset: Pick<components['schemas']['AssetSummary'], 'id' | 'media_type' | 'original_filename'>
): Promise<void> {
	const src = `/api/assets/${asset.id}/save-to-device`;
	const filename = asset.original_filename ?? asset.id;
	const reachable = await isThere(src);
	if (reachable !== 'there') {
		announceUnreachable({ id: asset.id, name: filename }, reachable);
		return;
	}
	triggerDownload(src, filename);
	toasts.show(['Saved ', thing('asset', asset.id, filename)]);
}

/** Save a whole selection, each a download under the name it was imported under. */
export async function saveEach(
	assets: Pick<components['schemas']['AssetSummary'], 'id' | 'original_filename'>[]
): Promise<void> {
	const went: string[] = [];
	const missed: Named[] = [];
	/* Counted apart from the missing: only a locked vault is something somebody can act on. */
	let locked = 0;
	const placed: Named[] = [];
	for (const asset of assets) {
		const src = `/api/assets/${asset.id}/save-to-device`;
		const name = asset.original_filename ?? asset.id;
		const reachable = await isThere(src);
		if (reachable === 'there') {
			triggerDownload(src, name);
			went.push(name);
		} else if (reachable === 'locked') {
			locked += 1;
		} else if (reachable === 'placed') {
			placed.push({ id: asset.id, name });
		} else {
			missed.push({ id: asset.id, name });
		}
	}
	const left = missed.length + locked + placed.length;
	/* Three cases, since "eleven of twelve went" is what somebody needs to hear. */
	if (went.length === 0) {
		announceLeftBehind(missed, locked, placed, null);
		return;
	}
	if (left > 0) {
		announceLeftBehind(
			missed,
			locked,
			placed,
			`${went.length} of ${counted(assets.length)} files downloaded.`
		);
		return;
	}
	toasts.show(
		went.length === 1
			? 'Downloaded. The file is in your downloads folder, ready to drag anywhere.'
			: `Downloading ${counted(went.length)} files. Find them in your downloads.`
	);
}

/** A file left behind, as `filesNamed` names one. */
type Named = { id: string; name: string };

/** What a selection left behind, the vault first: only it can be acted on, with Unlock. */
function announceLeftBehind(
	missed: readonly Named[],
	locked: number,
	placed: readonly Named[],
	went: string | null
): void {
	const lead = went ? `${went} ` : '';
	if (locked > 0) {
		const many = locked === 1 ? 'One file is' : `${counted(locked)} files are`;
		toasts.show(
			`${lead}${many} in your vault. Unlock the vault to save ${locked === 1 ? 'it' : 'them'}.`,
			{
				tone: 'error',
				icon: 'lock',
				action: { label: 'Unlock', run: () => vaultPrompt.ask() }
			}
		);
		return;
	}
	if (missed.length === 0) {
		toasts.show([lead, ...unplaceable(placed)], { tone: 'error' });
		return;
	}
	toasts.show([lead, ...missing(missed)], { tone: 'error' });
}

/** The server's 422 in this screen's words: a HEAD has no body to read. */
function unplaceable(files: readonly Named[]): (string | ToastPiece)[] {
	const saved = files.length === 1 ? "the file wasn't" : "they weren't";
	return [
		"Sift couldn't remove the GPS location from ",
		...filesNamed(files),
		`, so ${saved} saved.`
	];
}

function missing(files: readonly Named[]): (string | ToastPiece)[] {
	const gone =
		files.length === 1
			? ". The file isn't in its folder any more."
			: ". They aren't in their folders any more.";
	return ["Sift couldn't get ", ...filesNamed(files), gone];
}

/*
 * Is the file there, asked by HEAD before anything claims it arrived: a download anchor tells the
 * page nothing. "There" on anything but a clean refusal. Three-valued, since a locked vault's 423
 * must not read as a missing file.
 */
type Reachable = 'there' | 'gone' | 'locked' | 'placed';

async function isThere(src: string): Promise<Reachable> {
	try {
		const answer = await fetchInSession(src, { method: 'HEAD' });
		if (answer.status === 423) return 'locked';
		/* A location the server could not take out: said here, not a silent failed download. */
		if (answer.status === 422) return 'placed';
		return answer.status === 404 || answer.status === 410 ? 'gone' : 'there';
	} catch {
		return 'there';
	}
}

/** Say the file could not be had, in the words for the reason, with Unlock for a locked vault. */
function announceUnreachable({ id, name }: Named, why: Reachable): void {
	const named = thing('asset', id, name);
	if (why === 'locked') {
		/* This screen's words: a HEAD carries no body with the server's. */
		toasts.show(
			["Sift couldn't get ", named, '. The file is in your vault. Unlock the vault to save it.'],
			{
				tone: 'error',
				icon: 'lock',
				action: { label: 'Unlock', run: () => vaultPrompt.ask() }
			}
		);
		return;
	}
	if (why === 'placed') {
		toasts.show(unplaceable([{ id, name }]), { tone: 'error' });
		return;
	}
	toasts.show(missing([{ id, name }]), { tone: 'error' });
}

async function copyImageToClipboard(src: string): Promise<'copied' | 'refused' | 'failed'> {
	try {
		const answer = await fetchInSession(src);
		if (answer.status === FORBIDDEN) {
			announceForbidden(await sentenceOf(answer));
			return 'refused';
		}
		// Any other refusal is not a picture: the download below asks again and says why.
		if (!answer.ok) return 'failed';
		if (!(await copyPicture(await answer.blob()))) return 'failed';
		shutter(null);
		toasts.show('Copied to clipboard', { tone: 'success' });
		return 'copied';
	} catch {
		return 'failed';
	}
}

/* The answer `/outgoing` and `/local-file` give a guest while Guests can save files is off. */
const FORBIDDEN = 403;

/** The server's own sentence from a refusal's body, or null when it sent none. */
async function sentenceOf(answer: Response): Promise<string | null> {
	try {
		const body: unknown = await answer.json();
		const detail = (body as { detail?: unknown } | null)?.detail;
		return typeof detail === 'string' && detail.trim() !== '' ? detail.trim() : null;
	} catch {
		return null;
	}
}

/** Say a 403 in the server's words, with a capital: the server's sentence starts lower case. */
function announceForbidden(sentence: string | null): void {
	const said = sentence ?? "You don't have permission to save this file.";
	toasts.show(said.charAt(0).toUpperCase() + said.slice(1), { tone: 'error' });
}

/**
 * Whether the desktop shell's drag was refused by `/local-file` with a 403, and in what words:
 * undefined when it was not, null when it was without words. The shell reports only that the drag
 * did not go, so the route is asked again for its reason.
 */
async function dragRefusal(id: string): Promise<string | null | undefined> {
	try {
		const answer = await fetchInSession(`/api/assets/${id}/local-file`);
		return answer.status === FORBIDDEN ? await sentenceOf(answer) : undefined;
	} catch {
		return undefined;
	}
}

const NOT_COPIED =
	"Sift couldn't copy the image, so Sift downloaded the image instead. Find it in your downloads folder.";
const DOWNLOADED = 'Downloaded. The file is in your downloads folder, ready to drag anywhere.';

async function download({ id, src, filename }: Copyable, said = DOWNLOADED): Promise<void> {
	// Asked before it is claimed. See `isThere`.
	const reachable = await isThere(src);
	if (reachable !== 'there') {
		announceUnreachable({ id, name: filename }, reachable);
		return;
	}
	triggerDownload(src, filename);
	toasts.show(said);
}

export function triggerDownload(src: string, filename: string): void {
	const link = document.createElement('a');
	link.href = src;
	link.download = filename;
	link.rel = 'noopener';
	// Attached for the click: some browsers ignore a download on a detached anchor.
	document.body.appendChild(link);
	link.click();
	link.remove();
}
