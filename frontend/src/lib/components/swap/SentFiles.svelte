<script lang="ts">
	/*
	 * Files a guest was sent in earlier swaps, each with its picture, its name as a link and the
	 * day it was sent: a first few, then more by a press, read a page at a time.
	 * NOT ON THE GALLERY: it reads this library's own record of what was sent.
	 */
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import { ShowMore } from '$lib/components/common';
	import { whenText } from '$lib/components/common/history';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import { openAssetInstead } from '$lib/player/asset-view';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { REQUEST_WORDS, type SentBefore } from '$lib/swap/requests';

	interface Props {
		/** How many there are in all. */
		total: number;
		/** The page of them from `offset` on. */
		read: (offset: number) => Promise<{ items: SentBefore[]; total: number }>;
		/** The time the list was read, in seconds. */
		now: number;
	}

	let { total, read, now }: Props = $props();

	let files = $state<SentBefore[]>([]);
	const steps = new FirstFew(() => total, { held: () => files.length, fetch: more });

	async function more(): Promise<void> {
		try {
			const page = await read(files.length);
			const held = new Set(files.map((file) => file.id));
			files = [...files, ...page.items.filter((file) => !held.has(file.id))];
		} catch (error) {
			toasts.show(REQUEST_WORDS.sentFailed, { tone: 'error', failure: error });
		}
	}
	$effect(() => {
		if (total > 0 && files.length === 0) void more();
	});
</script>

<ul class="files">
	{#each steps.of(files) as file (file.id)}
		<li>
			<span class="picture">
				<Thumb
					kind="asset"
					id={file.id}
					art={file.art}
					href="/asset/{file.id}"
					onclick={(event) => openAssetInstead(event, file.id)}
				/>
			</span>
			<span class="file">
				<AssetLink id={file.id}>{file.name ?? REQUEST_WORDS.unnamed(file)}</AssetLink>
				<span class="note">{REQUEST_WORDS.sentOn(whenText(file.sent_at, now))}</span>
			</span>
		</li>
	{/each}
</ul>
<ShowMore of={steps} noun="files" />

<style>
	.files {
		display: grid;
		gap: var(--space-2);
		margin: var(--space-2) 0 0;
		padding: 0;
		list-style: none;
	}

	.files li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.picture {
		flex: none;
	}

	.file {
		flex: 1;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
