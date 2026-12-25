lha-spec/1	stage=s1	steps=88
step	id=f-sock-all	template=rd-fixed	serves=B-08	needs=none	set=k-tcp	cap=2048
step	id=f-netcfg	template=rd-fixed	serves=B-21	needs=none	set=k-netcfg	cap=1024
step	id=f-ip-addr	template=ip	serves=B-21	needs=none	obj=addr
step	id=f-ip-link	template=ip	serves=B-21	needs=none	obj=link
step	id=f-ip-route	template=ip	serves=B-21	needs=none	obj=route
step	id=f-ip-route6	template=ip	serves=B-21	needs=none	obj=route6
step	id=f-ip-rule	template=ip	serves=B-21	needs=none	obj=rule
step	id=f-ip-neigh	template=ip	serves=B-21	needs=none	obj=neigh
step	id=f-links	template=ps-links	serves=B-14	needs=none	view=links
step	id=f-ps-args	template=ps-args	serves=B-13	needs=none
step	id=f-dmesg	template=dmesg	serves=B-24	needs=none
step	id=f-sessions	template=fs-list	serves=B-10	needs=none	set=k-sessions	depth=1
step	id=f-fds	template=ps-links	serves=B-18	needs=none	view=fds
step	id=f-netstat-a	template=netstat	serves=B-08	needs=none	view=all
step	id=f-ss-l	template=ss	serves=B-07	needs=none	view=listen
step	id=f-delexe	template=px-hash	serves=B-15	needs=none	set=x-deleted-exe
step	id=f-mounts	template=rd-fixed	serves=B-20	needs=none	set=k-mounts	cap=1024
step	id=f-moddir	template=fs-list	serves=B-19	needs=none	set=k-moddir	depth=1
step	id=f-ss-a	template=ss	serves=B-08	needs=none	view=all
step	id=f-netns-tcp	template=sock-listen	serves=B-74	needs=none	set=x-netns-tcp
step	id=f-netns	template=rd-fixed	serves=B-74	needs=none	set=x-netns	cap=64
step	id=f-nft	template=nft-list	serves=B-27	needs=none
step	id=f-ipt-ver	template=ipt-ver	serves=B-27	needs=none
step	id=f-ipt4	template=ipt-save	serves=B-27	needs=none	fam=4	table=all
step	id=f-ipt6	template=ipt-save	serves=B-27	needs=none	fam=6	table=all
step	id=f-ipset	template=ipset-save	serves=B-28	needs=none
step	id=f-fwd-zones	template=fwd-zones	serves=B-30	needs=none
step	id=f-ident	template=rd-fixed	serves=B-03	needs=none	set=k-ident	cap=64
step	id=f-pw-age	template=pw-age	serves=B-39	needs=none
step	id=f-login	template=cfg-get	serves=B-57	needs=none	set=c-login	dset=login
step	id=f-login-hash	template=fs-hash	serves=B-57	needs=none	set=c-login
step	id=f-sshd-meta	template=fs-stat	serves=B-43	needs=none	set=c-sshd
step	id=f-sshd	template=cfg-get	serves=B-43	needs=none	set=c-sshd	dset=sshd
step	id=f-sshd-hash	template=fs-hash	serves=B-43	needs=none	set=c-sshd
step	id=f-keys	template=rd-trust	serves=B-41	needs=none	set=t-homes-auth	cap=1024
step	id=f-client-meta	template=fs-stat	serves=B-41	needs=none	set=t-homes-client
step	id=f-client	template=rd-trust	serves=B-41	needs=none	set=t-homes-client	cap=1024
step	id=f-client-hash	template=fs-hash	serves=B-41	needs=none	set=t-homes-client
step	id=f-sshdirs	template=fs-list	serves=B-42	needs=none	set=t-homes-ssh	depth=1
step	id=f-hist-admin	template=rd-history	serves=B-45	needs=none	set=h-admin	cap=4096
step	id=f-access	template=rd-access	serves=B-40	needs=none	set=c-authz	cap=256
step	id=f-persist	template=rd-persist	serves=B-46	needs=none	set=p-all	cap=1024
step	id=f-persist-user	template=rd-persist	serves=B-47	needs=none	set=p-homes-units	cap=1024
step	id=f-shell-meta	template=fs-stat	serves=B-50	needs=none	set=p-homes-shell
step	id=f-shell-hash	template=fs-hash	serves=B-50	needs=none	set=p-homes-shell
step	id=f-vendor	template=fs-list	serves=B-47	needs=none	set=p-systemd-vendor	depth=1
step	id=f-vendor-hash	template=fs-hash	serves=B-47	needs=none	set=p-systemd-vendor
step	id=f-kmod	template=fs-list	serves=B-52	needs=none	set=p-kmod-extra	depth=2
step	id=f-kmod-hash	template=fs-hash	serves=B-52	needs=none	set=p-kmod-extra
step	id=f-env	template=fs-list	serves=B-49	needs=none	set=c-env	depth=1
step	id=f-env-hash	template=fs-hash	serves=B-49	needs=none	set=c-env
step	id=f-roots	template=fs-list	serves=B-54	needs=none	set=c-roots	depth=1
step	id=f-roots-hash	template=fs-hash	serves=B-54	needs=none	set=c-roots
step	id=f-bin	template=fs-list	serves=B-48	needs=none	set=s-bin	depth=1
step	id=f-boot	template=fs-list	serves=B-59	needs=none	set=s-boot	depth=1
step	id=f-boot-hash	template=fs-hash	serves=B-59	needs=none	set=s-boot
step	id=f-rpm	template=pkg-rpm	serves=B-60	needs=none
step	id=f-dpkg	template=rd-fixed	serves=B-60	needs=none	set=pkg-dpkg	cap=16384
step	id=f-audit-hash	template=fs-hash	serves=B-56	needs=none	set=c-audit
step	id=f-log-hash	template=fs-hash	serves=B-56	needs=none	set=c-logging
step	id=f-proc-env	template=p-env	serves=B-16	needs=none
step	id=f-harden	template=rd-fixed	serves=B-26	needs=none	set=k-harden	cap=64
step	id=f-voldirs	template=fs-list	serves=B-23	needs=none	set=vol-dirs	depth=2
step	id=f-volhash	template=fs-hash	serves=B-23	needs=none	set=x-volfiles
step	id=f-logins	template=cp-log	serves=B-11	needs=none	set=l-logins
step	id=f-hist-meta	template=fs-stat	serves=B-45	needs=none	set=h-all
step	id=f-clockfiles	template=rd-fixed	serves=B-02	needs=none	set=k-clock	cap=64
step	id=f-ids	template=fs-list	serves=B-37	needs=none	set=k-ids	depth=1
step	id=f-hostkeys	template=rd-trust	serves=B-03	needs=none	set=t-ssh-host	cap=1024
step	id=f-tools	template=fs-hash	serves=B-04	needs=none	set=x-tools
step	id=f-nss	template=cfg-get	serves=B-54	needs=none	set=c-resolver	dset=resolver
step	id=f-audit-conf	template=cfg-get	serves=B-05	needs=none	set=c-audit	dset=auditd
step	id=f-never	template=fs-stat	serves=B-42	needs=none	set=s-never
step	id=f-access-fw	template=rd-access	serves=B-29	needs=none	set=c-fw	cap=256
step	id=f-log-jrn	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=journald
step	id=f-log-fwd	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=rsyslog-fwd
step	id=f-log-rot	template=cfg-get	serves=B-56	needs=none	set=c-logging	dset=logrotate
step	id=f-logrot-state	template=rd-fixed	serves=B-65	needs=none	set=logrot-state	cap=1024
step	id=f-log-derived-list	template=fs-list	serves=B-63	needs=none	set=l-derived-dirs	depth=1
step	id=f-log-derived	template=fs-stat	serves=B-63	needs=none	set=l-derived
step	id=f-jr-boots	template=jr-meta	serves=B-64	needs=none	q=boots
step	id=f-jr-header	template=jr-meta	serves=B-64	needs=none	q=header
step	id=f-web-conf	template=cfg-get	serves=B-69	needs=none	set=w-conf	dset=httpd
step	id=f-web-nginx	template=cfg-get	serves=B-69	needs=none	set=w-conf	dset=nginx
step	id=f-web-hash	template=fs-hash	serves=B-69	needs=none	set=w-conf
step	id=f-web-mods	template=fs-list	serves=B-72	needs=none	set=w-mods	depth=1
step	id=f-web-mods-hash	template=fs-hash	serves=B-72	needs=none	set=w-mods
step	id=f-web-logs	template=fs-list	serves=B-71	needs=none	set=w-logs	depth=2
