lha-spec/1	stage=s0	steps=20
step	id=p-ident	template=win-ident	serves=B-03	needs=none
step	id=p-args	template=win-proc	serves=B-13	needs=none	q=args
step	id=p-net	template=win-net	serves=B-08	needs=none	q=all
step	id=p-resolve	template=win-resolve	serves=B-22	needs=none
step	id=p-route	template=win-route	serves=B-21	needs=none
step	id=p-volumes	template=win-volume	serves=B-20	needs=none
step	id=p-temp	template=win-temp	serves=B-23	needs=none
step	id=p-history	template=win-history	serves=B-45	needs=none
step	id=p-tasks	template=win-task	serves=B-46	needs=none
step	id=p-wmi	template=win-wmi	serves=B-49	needs=none
step	id=p-fw	template=win-fw	serves=B-30	needs=none	q=state
step	id=p-remote	template=win-reg	serves=B-43	needs=none	q=remote
step	id=p-logset	template=win-reg	serves=B-56	needs=none	q=logging
step	id=p-ev-change	template=win-event	serves=B-65	needs=none	q=change
step	id=p-ev-system	template=win-event	serves=B-65	needs=none	q=system
step	id=p-ev-logon	template=win-event	serves=B-11	needs=none	q=logon
step	id=p-ev-rdp	template=win-event	serves=B-11	needs=none	q=rdp
step	id=p-ev-malware	template=win-event	serves=B-55	needs=none	q=malware
step	id=p-ev-clock	template=win-event	serves=B-02	needs=none	q=clock
step	id=p-ev-script	template=win-event	serves=B-65	needs=none	q=script
