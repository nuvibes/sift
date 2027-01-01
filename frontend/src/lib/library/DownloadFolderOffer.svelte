<script lang="ts">
	/* LIVE: nothing moves it (the stored default, read at the moment an offer is weighed and written back immediately) */
	import { api, ApiError } from '$lib/api/client';
	import { Button, Panel, Problem } from '$lib/components/common';
	import PathText from '$lib/components/PathText.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import type { Library, Root } from './library.svelte';
	import type { components } from '$lib/api/schema';
	import { momentary } from '$lib/tips/greyed';

	type SiteOptions = components['schemas']['SiteOptionsResponse'];
	type FolderView = components['schemas']['FolderView'];

	const EVERYTHING = '*default*';
	const PROPOSED = 'Sift Downloads';

	let { library }: { library: Library } = $props();

	let offered = $state<Root | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);

	let sawNoFolders = false;
	let considered = false;

	$effect(() => {
		if (library.loading || !library.canManage) return;
		if (library.roots.length === 0) {
			sawNoFolders = !library.hiddenLeftOut;
			return;
		}
		if (!sawNoFolders || considered) return;
		considered = true;
		void consider(library.roots[0]);
	});

	async function consider(root: Root): Promise<void> {
		try {
			const stored = await api.get<SiteOptions>('/site-options');
			if (stored.default.dest_folder_id) return;
		} catch {
			return;
		}
		offered = root;
	}

	const proposedPath = $derived.by(() => {
		if (!offered) return '';
		const separator = offered.path.includes('\\') ? '\\' : '/';
		return `${offered.path.replace(/[\\/]+$/, '')}${separator}${PROPOSED}`;
	});

	async function use(): Promise<void> {
		const root = offered;
		if (!root || busy) return;
		const top = library.folders.find((one) => one.root_id === root.id && one.parent_id === null);
		if (!top) {
			problem =
				"Sift couldn't find that library folder. Choose a download folder in Settings > Downloads instead.";
			return;
		}
		busy = true;
		problem = null;
		try {
			const made = await api.post<FolderView>('/library/folders/placed', {
				body: { parent_id: top.id, name: PROPOSED }
			});
			const stored = await api.get<SiteOptions>('/site-options');
			await api.put(`/site-options/${encodeURIComponent(EVERYTHING)}`, {
				body: {
					naming: stored.default.naming,
					dest_folder_id: made.id,
					downloader: stored.default.downloader ?? null
				}
			});
			offered = null;
			void library.load();
			toasts.show(['Downloads will go to ', thing('folder', made.id, made.name)], {
				tone: 'success'
			});
		} catch (error) {
			problem =
				error instanceof ApiError
					? (error.detail ?? error.message)
					: "Sift couldn't create the Sift Downloads folder. Try again, or choose another folder.";
		} finally {
			busy = false;
		}
	}

	function change(): void {
		offered = null;
		openSettings('downloads', 'downloads.name_template');
	}

	function skip(): void {
		offered = null;
	}
</script>

{#if offered}
	<Panel label="Download folder">
		<p class="said">
			Create <span class="path">
				<PathText path={proposedPath} />
			</span> as your default download folder?
		</p>
		<Problem message={problem} />
		<div class="answers">
			<Button
				tone="primary"
				icon="create_new_folder"
				disabled={momentary(busy)}
				onclick={() => void use()}
			>
				Create this folder
			</Button>
			<Button disabled={momentary(busy)} onclick={change}>Choose another</Button>
			<Button disabled={momentary(busy)} onclick={skip}>Skip</Button>
		</div>
	</Panel>
{/if}

<style>
	.said {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.path {
		overflow-wrap: anywhere;
	}

	.answers {
		display: flex;
		gap: var(--space-2);
	}
</style>
