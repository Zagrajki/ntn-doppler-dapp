#!/bin/bash
# gNB and UE configuration files (LEO and GEO NTN).
set -e
. "$(dirname "$0")/env.sh"
mkdir -p "$CONF"
SRC=$WORK/oai/ci-scripts/conf_files
cp $SRC/gnb.sa.band254.u0.25prb.rfsim.ntn.conf     $CONF/gnb_ntn_geo.conf
cp $SRC/gnb.sa.band254.u0.25prb.rfsim.ntn-leo.conf $CONF/gnb_ntn_leo.conf
for f in $CONF/gnb_ntn_geo.conf $CONF/gnb_ntn_leo.conf; do
  sed -i -e 's/192\.168\.71\.140/192.168.71.129/' \
         -e '/min_rxtxtime/a\    additional_ul_tdas = "0:7";' \
         -e '/serverport/a\  speed = 1;' $f
  cat >> $f <<'EOC'

E3Configuration : {
  link      = "zmq";    # zmq | posix
  transport = "ipc";    # ipc | tcp | sctp
  encoding  = "asn1";   # asn1 | json
};
EOC
done
# GEO with a channel model: needed for noise and for the constant CFO of patch A
cat > $CONF/channelmod_geo.conf <<'EOC'
channelmod = {
  max_chan = 10;
  modellist = "modellist_rfsimu_1";
  modellist_rfsimu_1 = (
    { model_name = "rfsimu_channel_enB0"; type = "AWGN"; noise_power_dB = -10; offset = 1833524; },
    { model_name = "rfsimu_channel_ue0";  type = "AWGN"; noise_power_dB = -10; offset = 1833524; }
  );
};
EOC
sed 's/options = ();/options = ("chanmod");/' $CONF/gnb_ntn_geo.conf | cat - $CONF/channelmod_geo.conf > $CONF/gnb_ntn_geo_chan.conf
sed '/^channelmod = {/,$d' $SRC/nrue.uicc.conf | cat - $CONF/channelmod_geo.conf > $CONF/ue_ntn_geo_chan.conf
cp $SRC/nrue.uicc.ntn-leo.conf $CONF/ue_ntn_leo.conf
cp $SRC/nrue.uicc.conf $CONF/ue_ntn_geo.conf
grep -c "129/26\|additional_ul_tdas\|speed = 1\|E3Configuration" $CONF/gnb_ntn_geo.conf $CONF/gnb_ntn_leo.conf
grep -c "modellist_rfsimu_1 = (" $CONF/gnb_ntn_geo_chan.conf $CONF/ue_ntn_geo_chan.conf
grep -n "options" $CONF/gnb_ntn_geo_chan.conf
