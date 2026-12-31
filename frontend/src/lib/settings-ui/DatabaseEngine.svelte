<script lang="ts">
	/* Settings > Updates: which SQLite the library runs on, and whether it carries the fix for the
	 * fault in its write-ahead log that can, rarely, damage a library. An admin's: the reading is
	 * part of the health detail only an admin is given. */
	import { onMount } from 'svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { sqliteEngine, type SqliteEngine } from '$lib/shell/health';

	const SAID = {
		label: 'Database engine',
		fact: (version: string) => `SQLite ${version}`,
		fixed: "Sift's version of SQLite includes a fix for a rare bug that could damage a library.",
		affected:
			"Sift's version of SQLite has a rare bug that could damage a library. Update Sift to fix this."
	};

	let engine = $state<SqliteEngine | null>(null);

	onMount(() => {
		void sqliteEngine().then((answer) => (engine = answer));
	});
</script>

{#if engine}
	<SettingGroup id="updates.database_engine">
		<FactRow
			label={SAID.label}
			help={engine.fixed ? SAID.fixed : SAID.affected}
			fact={SAID.fact(engine.version)}
		/>
	</SettingGroup>
{/if}
