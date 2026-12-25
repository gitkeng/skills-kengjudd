lha-spec/1	stage=s0	steps=49
step	id=p-dmesg	template=dmesg	serves=B-24	needs=none
step	id=p-sock-all	template=rd-fixed	serves=B-08	needs=none	set=k-tcp	cap=2048
step	id=p-netcfg	template=rd-fixed	serves=B-21	needs=none	set=k-netcfg	cap=1024
step	id=p-sessions	template=fs-list	serves=B-10	needs=none	set=k-sessions	depth=1
step	id=p-links	template=ps-links	serves=B-14	needs=none	view=links
step	id=p-fds	template=ps-links	serves=B-18	needs=none	view=fds
step	id=p-ps-args	template=ps-args	serves=B-13	needs=none
step	id=p-env	template=p-env	serves=B-16	needs=none
step	id=p-netstat-a	template=netstat	serves=B-08	needs=none	view=all
step	id=p-ss-l	template=ss	serves=B-07	needs=none	view=listen
step	id=p-delexe	template=px-hash	serves=B-15	needs=none	set=x-deleted-exe
step	id=p-mounts	template=rd-fixed	serves=B-20	needs=none	set=k-mounts	cap=1024
step	id=p-moddir	template=fs-list	serves=B-19	needs=none	set=k-moddir	depth=1
step	id=p-harden	template=rd-fixed	serves=B-26	needs=none	set=k-harden	cap=64
step	id=p-voldirs	template=fs-list	serves=B-23	needs=none	set=vol-dirs	depth=2
step	id=p-volhash	template=fs-hash	serves=B-23	needs=none	set=x-volfiles
step	id=p-logins	template=cp-log	serves=B-11	needs=none	set=l-logins
step	id=p-hist-meta	template=fs-stat	serves=B-45	needs=none	set=h-all
step	id=p-hist-admin	template=rd-history	serves=B-45	needs=none	set=h-admin	cap=1024
step	id=p-ident	template=rd-fixed	serves=B-03	needs=none	set=k-ident	cap=64
step	id=p-clockfiles	template=rd-fixed	serves=B-02	needs=none	set=k-clock	cap=64
step	id=p-ids	template=fs-list	serves=B-37	needs=none	set=k-ids	depth=1
step	id=p-hostkeys	template=rd-trust	serves=B-03	needs=none	set=t-ssh-host	cap=64
step	id=p-tools	template=fs-hash	serves=B-04	needs=none	set=x-tools
step	id=p-nss	template=cfg-get	serves=B-54	needs=none	set=c-resolver	dset=resolver
step	id=p-audit-conf	template=cfg-get	serves=B-05	needs=none	set=c-audit	dset=auditd
step	id=p-never	template=fs-stat	serves=B-42	needs=none	set=s-never
step	id=p-persist	template=rd-persist	serves=B-46	needs=none	set=p-all	cap=64
step	id=p-persist-user	template=rd-persist	serves=B-47	needs=none	set=p-homes-units	cap=64
step	id=p-keys	template=rd-trust	serves=B-41	needs=none	set=t-homes-auth	cap=64
step	id=p-access	template=rd-access	serves=B-40	needs=none	set=c-authz	cap=256
step	id=p-access-fw	template=rd-access	serves=B-29	needs=none	set=c-fw	cap=256
step	id=p-log-jrn	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=journald
step	id=p-log-fwd	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=rsyslog-fwd
step	id=p-log-rot	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=logrotate
step	id=p-logrot-state	template=rd-fixed	serves=B-65	needs=none	set=logrot-state	cap=1024
step	id=p-log-derived-list	template=fs-list	serves=B-63	needs=none	set=l-derived-dirs	depth=1
step	id=p-log-derived	template=fs-stat	serves=B-63	needs=none	set=l-derived
step	id=p-jr-boots	template=jr-meta	serves=B-64	needs=none	q=boots
step	id=p-jr-header	template=jr-meta	serves=B-64	needs=none	q=header
step	id=x-sock-listen	template=sock-listen	serves=B-77	needs=none	set=k-tcp
step	id=x-sock-udp	template=rd-fixed	serves=B-77	needs=none	set=k-udp	cap=1024
step	id=x-netstat-l	template=netstat	serves=B-77	needs=none	view=listen
step	id=x-ps	template=ps-short	serves=B-77	needs=none
step	id=x-links	template=ps-links	serves=B-77	needs=none	view=links
step	id=x-mods	template=rd-fixed	serves=B-77	needs=none	set=k-mods	cap=1024
step	id=x-moddir	template=fs-list	serves=B-77	needs=none	set=k-moddir	depth=1
step	id=x-trace	template=rd-fixed	serves=B-25	needs=none	set=k-trace	cap=1024
step	id=x-bpf	template=fs-list	serves=B-25	needs=none	set=k-bpf	depth=2
