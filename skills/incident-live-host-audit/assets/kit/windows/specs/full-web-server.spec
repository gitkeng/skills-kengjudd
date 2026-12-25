lha-spec/1	stage=s1	steps=27
step	id=f-ident	template=win-ident	serves=B-03	needs=none
step	id=f-args	template=win-proc	serves=B-13	needs=none	q=args
step	id=f-prochash	template=win-prochash	serves=B-14	needs=none
step	id=f-tasks	template=win-task	serves=B-46	needs=none
step	id=f-wmi	template=win-wmi	serves=B-49	needs=none
step	id=f-hijack	template=win-reg	serves=B-50	needs=none	q=hijack
step	id=f-lsa	template=win-reg	serves=B-44	needs=none	q=lsa
step	id=f-remote	template=win-reg	serves=B-43	needs=none	q=remote
step	id=f-logset	template=win-reg	serves=B-56	needs=none	q=logging
step	id=f-reboot	template=win-reg	serves=B-59	needs=none	q=reboot
step	id=f-fw	template=win-fw	serves=B-30	needs=none	q=state
step	id=f-fwrules	template=win-fw	serves=B-29	needs=none	q=rules
step	id=f-defender	template=win-defender	serves=B-55	needs=none	q=settings
step	id=f-hotfix	template=win-hotfix	serves=B-60	needs=none
step	id=f-programs	template=win-program	serves=B-60	needs=none
step	id=f-volumes	template=win-volume	serves=B-58	needs=none
step	id=f-shares	template=win-share	serves=B-54	needs=none
step	id=f-hosts	template=win-hosts	serves=B-54	needs=none
step	id=f-sshkeys	template=win-sshkey	serves=B-41	needs=none
step	id=f-temp	template=win-temp	serves=B-23	needs=none
step	id=f-route	template=win-route	serves=B-21	needs=none
step	id=f-changed	template=win-changed	serves=B-31	needs=none
step	id=f-iisconf	template=win-iis	serves=B-69	needs=none	q=config
step	id=f-iisrun	template=win-iis	serves=B-68	needs=none	q=run
step	id=f-iislogs	template=win-iis	serves=B-71	needs=none	q=logs
step	id=f-iisreq	template=win-iis	serves=B-71	needs=none	q=requests
step	id=f-iiscontent	template=win-iis	serves=B-70	needs=none	q=content
