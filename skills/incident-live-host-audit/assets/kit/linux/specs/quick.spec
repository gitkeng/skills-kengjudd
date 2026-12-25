lha-spec/1	stage=s1	steps=51
step	id=q-sock-all	template=rd-fixed	serves=B-08	needs=none	set=k-tcp	cap=2048
step	id=q-netcfg	template=rd-fixed	serves=B-21	needs=none	set=k-netcfg	cap=1024
step	id=q-ip-addr	template=ip	serves=B-21	needs=none	obj=addr
step	id=q-ip-link	template=ip	serves=B-21	needs=none	obj=link
step	id=q-ip-route	template=ip	serves=B-21	needs=none	obj=route
step	id=q-ip-route6	template=ip	serves=B-21	needs=none	obj=route6
step	id=q-ip-rule	template=ip	serves=B-21	needs=none	obj=rule
step	id=q-ip-neigh	template=ip	serves=B-21	needs=none	obj=neigh
step	id=q-links	template=ps-links	serves=B-14	needs=none	view=links
step	id=q-netns-tcp	template=sock-listen	serves=B-74	needs=none	set=x-netns-tcp
step	id=q-netns	template=rd-fixed	serves=B-74	needs=none	set=x-netns	cap=64
step	id=q-nft	template=nft-list	serves=B-27	needs=none
step	id=q-ipt-ver	template=ipt-ver	serves=B-27	needs=none
step	id=q-ipt4	template=ipt-save	serves=B-27	needs=none	fam=4	table=all
step	id=q-ipt6	template=ipt-save	serves=B-27	needs=none	fam=6	table=all
step	id=q-ipset	template=ipset-save	serves=B-28	needs=none
step	id=q-fwd-zones	template=fwd-zones	serves=B-30	needs=none
step	id=q-ps-args	template=ps-args	serves=B-13	needs=none
step	id=q-ident	template=rd-fixed	serves=B-03	needs=none	set=k-ident	cap=64
step	id=q-pw-age	template=pw-age	serves=B-39	needs=none
step	id=q-login	template=cfg-get	serves=B-57	needs=none	set=c-login	dset=login
step	id=q-login-hash	template=fs-hash	serves=B-57	needs=none	set=c-login
step	id=q-sshd-meta	template=fs-stat	serves=B-43	needs=none	set=c-sshd
step	id=q-sshd	template=cfg-get	serves=B-43	needs=none	set=c-sshd	dset=sshd
step	id=q-sshd-hash	template=fs-hash	serves=B-43	needs=none	set=c-sshd
step	id=q-keys	template=rd-trust	serves=B-41	needs=none	set=t-homes-auth	cap=64
step	id=q-client-meta	template=fs-stat	serves=B-41	needs=none	set=t-homes-client
step	id=q-client	template=rd-trust	serves=B-41	needs=none	set=t-homes-client	cap=256
step	id=q-client-hash	template=fs-hash	serves=B-41	needs=none	set=t-homes-client
step	id=q-sshdirs	template=fs-list	serves=B-42	needs=none	set=t-homes-ssh	depth=1
step	id=q-hist-admin	template=rd-history	serves=B-45	needs=none	set=h-admin	cap=1024
step	id=q-access	template=rd-access	serves=B-40	needs=none	set=c-authz	cap=256
step	id=q-persist	template=rd-persist	serves=B-46	needs=none	set=p-all	cap=64
step	id=q-persist-user	template=rd-persist	serves=B-47	needs=none	set=p-homes-units	cap=64
step	id=q-shell-meta	template=fs-stat	serves=B-50	needs=none	set=p-homes-shell
step	id=q-shell-hash	template=fs-hash	serves=B-50	needs=none	set=p-homes-shell
step	id=q-vendor	template=fs-list	serves=B-47	needs=none	set=p-systemd-vendor	depth=1
step	id=q-vendor-hash	template=fs-hash	serves=B-47	needs=none	set=p-systemd-vendor
step	id=q-kmod	template=fs-list	serves=B-52	needs=none	set=p-kmod-extra	depth=2
step	id=q-kmod-hash	template=fs-hash	serves=B-52	needs=none	set=p-kmod-extra
step	id=q-env	template=fs-list	serves=B-49	needs=none	set=c-env	depth=1
step	id=q-env-hash	template=fs-hash	serves=B-49	needs=none	set=c-env
step	id=q-roots	template=fs-list	serves=B-54	needs=none	set=c-roots	depth=1
step	id=q-roots-hash	template=fs-hash	serves=B-54	needs=none	set=c-roots
step	id=q-bin	template=fs-list	serves=B-48	needs=none	set=s-bin	depth=1
step	id=q-boot	template=fs-list	serves=B-59	needs=none	set=s-boot	depth=1
step	id=q-boot-hash	template=fs-hash	serves=B-59	needs=none	set=s-boot
step	id=q-rpm	template=pkg-rpm	serves=B-60	needs=none
step	id=q-dpkg	template=rd-fixed	serves=B-60	needs=none	set=pkg-dpkg	cap=16384
step	id=q-audit-hash	template=fs-hash	serves=B-56	needs=none	set=c-audit
step	id=q-log-hash	template=fs-hash	serves=B-56	needs=none	set=c-logging
