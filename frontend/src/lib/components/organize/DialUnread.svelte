<script lang="ts">
	import { Skeleton } from '$lib/components/common';
</script>

<span class="dial-unread"><Skeleton shape="block" fill /></span>

<style>
	.dial-unread {
		display: inline-block;
		inline-size: 12ch;
		block-size: var(--control-height);
	}
</style>
