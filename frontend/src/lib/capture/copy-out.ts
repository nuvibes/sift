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
	src: string;
	filename: string;
}

// quirk: An operating system's drag runs inside the mouse press, so one begun by a click drops at once
export function copyOutAction(kind: Copyable['kind']): 'copy' | 'download' {
	return kind === 'image' && canCopyPicture() ? 'copy' : 'download';
}

export async function copyOut(asset: Copyable): Promise<void> {
	if (asset.kind === 'image' && canCopyPicture()) {
		const copied = await copyImageToClipboard(asset.src);
		if (copied !== 'failed') return;
		await download(asset, NOT_COPIED);
		return;
	}
	await download(asset);
}

// quirk: Windows delivers a native drag back to the page that began it as Files, and dragend never comes
let nativeDragInFlight = false;

export function draggingOut(): boolean {
	return nativeDragInFlight;
}

export function dragOut(event: DragEvent, asset: { id: string; filename: string }): boolean {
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
			return;
		}
		await announceFailure(asset.filename, announced, asset.id);
	} catch {
		await announceFailure(asset.filename, announced, asset.id);
	} finally {
		stopWatching();
		nativeDragInFlight = false;
	}
}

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

export function saveActionLabel(mediaType: string, count = 1): string {
	if (count > 1) return `Save ${count.toLocaleString()} to device`;
	return copyOutAction(copyableKind(mediaType)) === 'copy' ? 'Copy image' : 'Save to device';
}

export function saveActionIcon(mediaType: string, count = 1): 'content_copy' | 'download' {
	if (count > 1) return 'download';
	return copyOutAction(copyableKind(mediaType)) === 'copy' ? 'content_copy' : 'download';
}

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

export async function saveEach(
	assets: Pick<components['schemas']['AssetSummary'], 'id' | 'original_filename'>[]
): Promise<void> {
	const went: string[] = [];
	const missed: Named[] = [];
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
			: `Downloading ${counted(went.length)} files to your downloads folder`
	);
}

type Named = { id: string; name: string };

function announceLeftBehind(
	missed: readonly Named[],
	locked: number,
	placed: readonly Named[],
	went: string | null
): void {
	const lead = went ? `${went} ` : '';
	if (locked > 0) {
		const many = locked === 1 ? 'One file is' : `${counted(locked)} files are`;
		toasts.show(`${lead}${many} hidden. Unlock Hidden to save ${locked === 1 ? 'it' : 'them'}.`, {
			tone: 'error',
			icon: 'lock',
			action: { label: 'Unlock', run: () => vaultPrompt.ask() }
		});
		return;
	}
	if (missed.length === 0) {
		toasts.show([lead, ...unplaceable(placed)], { tone: 'error' });
		return;
	}
	toasts.show([lead, ...missing(missed)], { tone: 'error' });
}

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
			? ". The file isn't in its folder anymore."
			: ". The files aren't in their folders anymore.";
	return ["Sift couldn't get ", ...filesNamed(files), gone];
}

// quirk: A browser tells a page nothing about how a download begun by an anchor went
type Reachable = 'there' | 'gone' | 'locked' | 'placed';

async function isThere(src: string): Promise<Reachable> {
	try {
		const answer = await fetchInSession(src, { method: 'HEAD' });
		if (answer.status === 423) return 'locked';
		if (answer.status === 422) return 'placed';
		return answer.status === 404 || answer.status === 410 ? 'gone' : 'there';
	} catch {
		return 'there';
	}
}

function announceUnreachable({ id, name }: Named, why: Reachable): void {
	const named = thing('asset', id, name);
	if (why === 'locked') {
		toasts.show(["Sift couldn't get ", named, '. The file is hidden. Unlock Hidden to save it.'], {
			tone: 'error',
			icon: 'lock',
			action: { label: 'Unlock', run: () => vaultPrompt.ask() }
		});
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
		if (!answer.ok) return 'failed';
		if (!(await copyPicture(await answer.blob()))) return 'failed';
		shutter(null);
		toasts.show('Copied to clipboard', { tone: 'success' });
		return 'copied';
	} catch {
		return 'failed';
	}
}

const FORBIDDEN = 403;

async function sentenceOf(answer: Response): Promise<string | null> {
	try {
		const body: unknown = await answer.json();
		const detail = (body as { detail?: unknown } | null)?.detail;
		return typeof detail === 'string' && detail.trim() !== '' ? detail.trim() : null;
	} catch {
		return null;
	}
}

function announceForbidden(sentence: string | null): void {
	const said = sentence ?? "You don't have permission to save this file.";
	toasts.show(said.charAt(0).toUpperCase() + said.slice(1), { tone: 'error' });
}

async function dragRefusal(id: string): Promise<string | null | undefined> {
	try {
		const answer = await fetchInSession(`/api/assets/${id}/local-file`);
		return answer.status === FORBIDDEN ? await sentenceOf(answer) : undefined;
	} catch {
		return undefined;
	}
}

const NOT_COPIED = "Sift couldn't copy the image, so it saved it to your downloads folder instead.";
const DOWNLOADED = 'Downloaded. The file is in your downloads folder.';

async function download({ id, src, filename }: Copyable, said = DOWNLOADED): Promise<void> {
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
	// quirk: Some browsers ignore a download on an anchor that is not in the document
	document.body.appendChild(link);
	link.click();
	link.remove();
}
