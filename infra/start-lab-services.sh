#!/usr/bin/env bash
set -euo pipefail
state="${1:?Pass a new or existing project-specific absolute state directory}"
if [[ "$state" != /* || ! "$state" =~ ^/[a-zA-Z0-9/_-]+$ ]]; then
  printf 'Use an absolute state path containing only path separators, letters, numbers, underscores and hyphens.\n' >&2
  exit 2
fi
mkdir -p "$state"/{conf,logs,run}
export HADOOP_CONF_DIR="$state/conf"
export HIVE_CONF_DIR="$state/conf"
export HADOOP_LOG_DIR="$state/logs"
export HADOOP_PID_DIR="$state/run"
export HADOOP_HEAPSIZE_MAX=384
export HADOOP_CLIENT_OPTS=-Xmx384m
if [[ -r "${HADOOP_HOME:-/opt/hadoop}/etc/hadoop/log4j.properties" ]]; then
  cp "${HADOOP_HOME:-/opt/hadoop}/etc/hadoop/log4j.properties" "$state/conf/"
fi

cat > "$state/conf/core-site.xml" <<EOF
<configuration>
  <property><name>fs.defaultFS</name><value>hdfs://127.0.0.1:19000</value></property>
  <property><name>hadoop.tmp.dir</name><value>$state/hadoop-tmp</value></property>
</configuration>
EOF
cat > "$state/conf/hdfs-site.xml" <<EOF
<configuration>
  <property><name>dfs.replication</name><value>1</value></property>
  <property><name>dfs.namenode.name.dir</name><value>file://$state/namenode</value></property>
  <property><name>dfs.datanode.data.dir</name><value>file://$state/datanode</value></property>
  <property><name>dfs.namenode.http-address</name><value>127.0.0.1:19870</value></property>
  <property><name>dfs.datanode.address</name><value>127.0.0.1:19866</value></property>
  <property><name>dfs.datanode.http.address</name><value>127.0.0.1:19864</value></property>
  <property><name>dfs.datanode.ipc.address</name><value>127.0.0.1:19867</value></property>
  <property><name>dfs.datanode.hostname</name><value>127.0.0.1</value></property>
  <property><name>dfs.permissions.enabled</name><value>false</value></property>
</configuration>
EOF
cat > "$state/conf/mapred-site.xml" <<EOF
<configuration>
  <property><name>mapreduce.framework.name</name><value>local</value></property>
</configuration>
EOF
cat > "$state/conf/hive-site.xml" <<EOF
<configuration>
  <property><name>javax.jdo.option.ConnectionURL</name><value>jdbc:derby:;databaseName=$state/metastore;create=true</value></property>
  <property><name>javax.jdo.option.ConnectionDriverName</name><value>org.apache.derby.iapi.jdbc.AutoloadedDriver</value></property>
  <property><name>hive.metastore.schema.verification</name><value>true</value></property>
  <property><name>hive.metastore.warehouse.dir</name><value>/user/hive/warehouse</value></property>
  <property><name>hive.server2.thrift.bind.host</name><value>127.0.0.1</value></property>
  <property><name>hive.server2.thrift.port</name><value>11000</value></property>
  <property><name>hive.server2.webui.port</name><value>11002</value></property>
  <property><name>hive.server2.authentication</name><value>NONE</value></property>
  <property><name>hive.server2.enable.doAs</name><value>false</value></property>
  <property><name>hive.execution.engine</name><value>mr</value></property>
  <property><name>hive.stats.autogather</name><value>false</value></property>
  <property><name>hive.compute.query.using.stats</name><value>false</value></property>
</configuration>
EOF

if [[ ! -f "$state/namenode/current/VERSION" ]]; then
  if [[ -d "$state/namenode" && -n "$(ls -A "$state/namenode")" ]]; then
    printf 'Existing NameNode directory did not validate. Use a different state path.\n' >&2
    exit 1
  fi
  hdfs namenode -format -nonInteractive >"$state/logs/format.log" 2>&1
fi
for daemon in namenode datanode; do
  if [[ ! -s "$state/run/$daemon.pid" ]] || ! kill -0 "$(cat "$state/run/$daemon.pid")" 2>/dev/null; then
    nohup hdfs "$daemon" >"$state/logs/$daemon.log" 2>&1 </dev/null &
    printf '%s\n' "$!" >"$state/run/$daemon.pid"
  fi
done
for ((attempt=1; attempt<=30; attempt++)); do
  if hdfs dfsadmin -report 2>>"$state/logs/hdfs-readiness.log" | grep -E 'Live datanodes \([1-9][0-9]*\)' >/dev/null \
      && hdfs dfs -mkdir -p /user/hive/warehouse /tmp 2>>"$state/logs/hdfs-readiness.log"; then
    break
  fi
  if ((attempt == 30)); then
    printf 'HDFS did not become ready. See %s/logs.\n' "$state" >&2
    exit 1
  fi
  sleep 2
done
if [[ ! -d "$state/metastore" ]]; then
  schematool -dbType derby -initSchema >"$state/logs/schema.log" 2>&1
fi
if [[ ! -s "$state/run/hive.pid" ]] || ! kill -0 "$(cat "$state/run/hive.pid")" 2>/dev/null; then
  nohup hiveserver2 >"$state/logs/hiveserver2.log" 2>&1 </dev/null &
  printf '%s\n' "$!" >"$state/run/hive.pid"
fi
for ((attempt=1; attempt<=30; attempt++)); do
  if beeline --silent=true -u jdbc:hive2://127.0.0.1:11000/default \
      -n "$(id -un)" -e 'SELECT 1' </dev/null >"$state/logs/hive-readiness.log" 2>&1; then
    break
  fi
  if ((attempt == 30)); then
    printf 'HiveServer2 did not become ready. See %s/logs.\n' "$state" >&2
    exit 1
  fi
  sleep 2
done
printf 'HDFS config: %s/conf\nHiveServer2: jdbc:hive2://127.0.0.1:11000/default\n' "$state"
