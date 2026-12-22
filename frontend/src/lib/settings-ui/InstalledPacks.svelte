<script lang="ts">
	/* Settings > Faces: the facial fingerprints files taken in, each with a Remove that takes out
	 * only what that file brought, and an Undo on its toast. */
	import { Button, ConfirmDialog } from '$lib/components/common';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { onRecord } from '$lib/shell/when';
	import { decided } from '$lib/organize/organize.svelte';
	import { installedPacks, removePack, type InstalledPack } from '$lib/people/fingerprint-packs';
	import { COPY } from './Faces.search';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		/** Bumped by the pane after an import, so the list is read again. */
		read: number;
		/** A file went or came back, so the pane's other lists changed. */
		onchanged: () => void;
	}

	let { read, onchanged }: Props = $props();

	let files = $state<InstalledPack[]>([]);
	let busy = $state<string | null>(null);
	let removing = $state<InstalledPack | null>(null);
	let removeOpen = $state(false);

	const nameOf = (file: InstalledPack) => file.name || COPY.installed.unnamed;

	async function readFiles() {
		try {
			files = await installedPacks();
		} catch {
			files = [];
		}
	}

	$effect(() => {
		void read;
		void readFiles();
	});

	async function remove(file: InstalledPack) {
		busy = file.id;
		try {
			const removed = await removePack(file.id);
			decided(COPY.installed.removed(nameOf(file)), removed.decision_id ?? null, {
				after: async () => {
					await readFiles();
					onchanged();
				}
			});
			await readFiles();
			onchanged();
		} catch {
			toasts.show(COPY.installed.couldNotRemove, { tone: 'error' });
		} finally {
			busy = null;
		}
	}
</script>

{#if files.length > 0}
	<div class="installed">
		<p class="label">{COPY.installed.label}</p>
		<ul class="files">
			{#each files as file (file.id)}
				<li>
					<span class="file">
						<span class="name">{nameOf(file)}</span>
						<span class="line">
							{COPY.installed.holds(file.faces, file.waiting)} &middot; {onRecord(
								file.installed_at / 1000,
								{ inline: true }
							)}
						</span>
					</span>
					<Button
						tone="ghost"
						busy={busy === file.id}
						disabled={momentary(busy !== null)}
						onclick={() => {
							removing = file;
							removeOpen = true;
						}}
					>
						{COPY.installed.remove}
					</Button>
				</li>
			{/each}
		</ul>
	</div>
{/if}

<ConfirmDialog
	bind:open={removeOpen}
	destructive
	title={COPY.installed.removeTitle(removing ? nameOf(removing) : '')}
	consequence={COPY.installed.removeConsequence(removing?.faces ?? 0, removing?.waiting ?? 0)}
	confirmLabel={COPY.installed.remove}
	onconfirm={() => {
		if (removing) void remove(removing);
	}}
/>

<style>
	.installed {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.label {
		margin: 0;
		color: var(--sift-ink);
	}

	/* The name and its line on the left, the Remove on the right. */
	.files {
		margin: 0;
		padding: var(--space-1) var(--space-3) var(--space-1) var(--space-2);
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.files li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
	}

	.file {
		display: flex;
		flex-direction: column;
		flex: 1 1 14rem;
		min-inline-size: 0;
	}

	.name {
		color: var(--sift-ink);
	}

	.line {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
