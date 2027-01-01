<script lang="ts">
	import { onMount } from 'svelte';

	import Button from '$lib/components/common/Button.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { bridge, type DownloadFolder } from '$lib/bridge';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY as PANE } from './StorageFolders.search';

	const COPY = PANE.saveFolder;

	let saveTo = $state<DownloadFolder | null>(null);

	onMount(() => {
		if (bridge.canChooseDownloadFolder())
			void bridge.downloadFolder().then((where) => (saveTo = where));
	});

	async function pickSaveFolder() {
		saveTo = await bridge.chooseDownloadFolder(true);
	}

	async function resetSaveFolder() {
		saveTo = await bridge.chooseDownloadFolder();
	}
</script>

{#if saveTo !== null}
	<section>
		<SectionHeading id="library.save_folder">{COPY.name}</SectionHeading>
		<p class="lede">{COPY.lede}</p>

		<SettingGroup>
			<LabelledRow
				label={COPY.label}
				help={COPY.help}
				helpId="save-folder-help"
				disclosure={COPY.disclosure}
				wide
			>
				{#snippet foot()}
					<code class="path" aria-describedby="save-folder-help">{saveTo?.path}</code>
				{/snippet}
				<div class="presses">
					<Button onclick={() => void pickSaveFolder()}>{COPY.choose}</Button>
					{#if saveTo?.chosen}
						<Button tone="ghost" onclick={() => void resetSaveFolder()}>
							{COPY.reset}
						</Button>
					{/if}
				</div>
			</LabelledRow>
		</SettingGroup>
	</section>
{/if}

<style>
	.lede {
		margin-block-end: var(--space-4);
	}

	.presses {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
	}

	.path {
		overflow-wrap: anywhere;
		font: var(--text-body-sm);
		color: var(--muted-foreground);
	}
</style>
