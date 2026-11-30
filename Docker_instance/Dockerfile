FROM adoptopenjdk/openjdk11:latest
#FROM ubuntu:18.04

# Optional Ubuntu mirror, for networks that block archive.ubuntu.com, e.g.
#   docker build --build-arg UBUNTU_MIRROR=http://mirror.csclub.uwaterloo.ca/ubuntu ...
# Left empty (the default), the image uses the stock Ubuntu mirrors as before.
ARG UBUNTU_MIRROR=
RUN if [ -n "$UBUNTU_MIRROR" ]; then \
      sed -i -e "s|http://archive.ubuntu.com/ubuntu|$UBUNTU_MIRROR|g" \
             -e "s|http://security.ubuntu.com/ubuntu|$UBUNTU_MIRROR|g" /etc/apt/sources.list ; \
    fi

# Install requirement (wget)
RUN apt-get update && apt-get install -y wget

#install git
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y git

ARG HOME=/home/geneset-cron
ENV HOMEDIR=$HOME

#create a home directory to store the needed file
RUN mkdir $HOMEDIR
WORKDIR $HOMEDIR

#assume that the codebase lives on the host as opposed to on the VM
# and is mapped using -v at start up.
#check out the geneset  codebase
#RUN git clone https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild.git

#install maven
RUN apt-get update -y && apt-get install maven -y

# install required programs
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    python2.7 \
    python2.7-dev \
    python3-pip \
    ssh \
    vim \
    curl \
    zip \
    unzip \
    make \
    gcc \
    libxml2-utils \
    tar \
    && apt-get autoremove \
    && apt-get clean

#install ant
ENV ANT_VERSION 1.10.12
RUN cd && \
    # archive.apache.org keeps every release; dlcdn only keeps the newest (1.10.12 there is a 404)
    wget -q https://archive.apache.org/dist/ant/binaries/apache-ant-${ANT_VERSION}-bin.tar.gz && \
    tar -xzf apache-ant-${ANT_VERSION}-bin.tar.gz && \
    mv apache-ant-${ANT_VERSION} /opt/ant && \
    rm apache-ant-${ANT_VERSION}-bin.tar.gz
ENV ANT_HOME /opt/ant
ENV PATH ${PATH}:/opt/ant/bin

#compile it in the start up script so that we can use the code dir on the 
# hosting VM
#compile the geneset tools jar
#WORKDIR $HOMEDIR/EnrichmentMap_monthlyGenesetBuild/GeneSetTools
#RUN ant -f GeneSetTools.xml jars

#install the required perl libraries
#add perl modules needed
RUN apt-get install -y cpanminus

#install need modules
RUN cpanm CPAN::Meta \
 LWP::Simple \
 XML::Parser \
 XML::Simple \
 Data::Dumper \
 Text::CSV \ 
 Getopt::Long 
 
#set up to run the docker entry script on start up - compile the jar 
COPY docker-entrypoint.sh /usr/local/bin/
# git checkouts do not always keep the executable bit; without it the container cannot start
RUN chmod 755 /usr/local/bin/docker-entrypoint.sh
RUN ln -s usr/local/bin/docker-entrypoint.sh / # backwards compat
ENTRYPOINT ["docker-entrypoint.sh"]

