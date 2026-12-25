lha-spec/1	stage=s1	steps=26
step	id=q-ident	template=win-ident	serves=B-03	needs=none
step	id=q-args	template=win-proc	serves=B-13	needs=none	q=args
step	id=q-prochash	template=win-prochash	serves=B-14	needs=none
step	id=q-tasks	template=win-task	serves=B-46	needs=none
step	id=q-wmi	template=win-wmi	serves=B-49	needs=none
step	id=q-hijack	template=win-reg	serves=B-50	needs=none	q=hijack
step	id=q-lsa	template=win-reg	serves=B-44	needs=none	q=lsa
step	id=q-remote	template=win-reg	serves=B-43	needs=none	q=remote
step	id=q-logset	template=win-reg	serves=B-56	needs=none	q=logging
step	id=q-reboot	template=win-reg	serves=B-59	needs=none	q=reboot
step	id=q-fw	template=win-fw	serves=B-30	needs=none	q=state
step	id=q-fwrules	template=win-fw	serves=B-29	needs=none	q=rules
step	id=q-defender	template=win-defender	serves=B-55	needs=none	q=settings
step	id=q-hotfix	template=win-hotfix	serves=B-60	needs=none
step	id=q-programs	template=win-program	serves=B-60	needs=none
step	id=q-volumes	template=win-volume	serves=B-58	needs=none
step	id=q-shares	template=win-share	serves=B-54	needs=none
step	id=q-hosts	template=win-hosts	serves=B-54	needs=none
step	id=q-sshkeys	template=win-sshkey	serves=B-41	needs=none
step	id=q-temp	template=win-temp	serves=B-23	needs=none
step	id=q-route	template=win-route	serves=B-21	needs=none
step	id=q-iisconf	template=win-iis	serves=B-69	needs=none	q=config
step	id=q-iisrun	template=win-iis	serves=B-68	needs=none	q=run
step	id=q-iislogs	template=win-iis	serves=B-71	needs=none	q=logs
step	id=q-iisreq	template=win-iis	serves=B-71	needs=none	q=requests
step	id=q-iiscontent	template=win-iis	serves=B-70	needs=none	q=content
