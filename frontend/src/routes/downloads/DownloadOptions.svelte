<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { Destinations } from '$lib/library/destinations.svelte';
	import { noteFolderUse, recallInterfaceState } from '$lib/shell/interface-state.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { fetchSettings, type SettingEntry } from '$lib/settings-ui/settings';
	import { openSettings } from '$lib/settings-ui/settings-view';

	const REMEMBER = 'download.remember';

	interface Props {
		dest?: string;
		remember?: boolean | null;
		open?: boolean;
		expired?: readonly string[];
		waiting?: readonly { name: string; downloads: number }[];
		oncookies: () => void;
	}

	let {
		dest = $bindable(''),
		remember = $bindable(null),
		open = $bindable(false),
		expired = [],
		waiting = [],
		oncookies
	}: Props = $props();

	let entry = $state<SettingEntry | null>(null);

	let flipped = false;

	const destinations = new Destinations();
	destinations.follow();

	async function chooseFolder(folderId: string) {
		if (!folderId) return;
		dest = folderId;
		noteFolderUse(folderId);
		await destinations.makeDefault(folderId);
		dest = '';
	}

	whenChanged(settingChanges, () => void readSettings());

	onMount(() => {
		void readSettings();
		void destinations.load();
		void recallInterfaceState();
	});

	async function readSettings() {
		try {
			const every = (await fetchSettings()).flatMap((section) => section.settings ?? []);
			const found = every.find((one) => one.key === REMEMBER);
			entry = found !== undefined && typeof found.value === 'boolean' ? found : null;
			if (entry !== null && !flipped) remember = entry.value === true;
		} catch {}
	}

	function flip() {
		flipped = true;
		remember = remember !== true;
	}

	const going = $derived(
		destinations.options.find((one) => one.value === dest)?.label ??
			destinations.defaultOption.label
	);

	const asking = $derived.by(() => {
		const said: string[] = [];
		if (expired.length === 1) said.push(`${expired[0]} needs new cookies`);
		else if (expired.length > 1) said.push(`${counted(expired.length)} Sites need new cookies`);
		const held = waiting.reduce((sum, one) => sum + one.downloads, 0);
		if (held > 0) {
			const from = waiting.length === 1 ? waiting[0].name : `${counted(waiting.length)} Sites`;
			said.push(
				held === 1
					? `1 download from ${from} is waiting for cookies`
					: `${counted(held)} downloads from ${from} are waiting for cookies`
			);
		}
		return said.length > 0 ? said.join(' \u00b7 ') : undefined;
	});
</script>

<MenuButton label="Options for Downloads" words="Options" bind:open>
	<ContextMenuGroup>
		<ContextMenuItem label="Edit cookies" icon="edit" note={asking} onselect={oncookies} />
		<ContextMenuItem
			label="Open settings"
			icon="settings"
			onselect={() => openSettings('downloads')}
		/>
		{#if session.isAdmin}
			<ContextMenuItem
				label="Start or join a Swap"
				icon="swap_horiz"
				onselect={() => void goto('/swap')}
			/>
		{/if}
	</ContextMenuGroup>
	{#if entry !== null}
		<ContextMenuGroup>
			<ContextMenuItem
				label={entry.label ?? entry.key}
				checked={remember === true}
				onselect={flip}
			/>
		</ContextMenuGroup>
	{/if}
	{#if destinations.folders.length > 0}
		<ContextMenuGroup>
			<ContextMenuItem label="Download folder" icon="folder" note={going}>
				{#each destinations.options as option (option.value)}
					<ContextMenuItem
						label={option.label}
						checked={dest === option.value}
						oneOf
						onselect={() => void chooseFolder(option.value)}
					/>
				{/each}
			</ContextMenuItem>
		</ContextMenuGroup>
	{/if}
</MenuButton>
