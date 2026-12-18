! Input: UTC year day_of_year seconds_of_day geodetic_lat_deg lon_deg height_km
! IRI-2020, compute the local profile from the spacecraft to 1500 km.
! Output: index, Ne m^-3, Tn Ti Te K, O+ percent, topside TECU, Ne at h, h+10, ...
program vleo_iri
  implicit none
  integer :: year,doy,i,n,ios,id
  logical :: jf(50)
  real(4) :: sec,lat,lon,h,oarr(100),outf(20,1000)
  real(8) :: tec
  character(24) :: mode
  call get_command_argument(1,mode)
  call read_ig_rz
  call readapf107
  id=0
  do
    read(*,*,iostat=ios)year,doy,sec,lat,lon,h
    if(ios/=0)exit
    if(year/=2024 .or. h<80 .or. h>1500)error stop 2
    jf=.true.
    jf([4,5,6,23,30,33,34,35,39,40,47])=.false.
    oarr=-1.0
    outf=-1.0
    n=floor((1500.-h)/10)+1
    if(mode=='--ne')then
      n=1
      jf(2)=.false.
      jf(3)=.false.
    endif
    call iri_sub(jf,0,lat,lon,year,-doy,sec/3600.+25.,h,h+10.*(n-1),10.,outf,oarr)
    tec=0.0d0
    do i=2,n
      if(outf(1,i).lt.0 .or. outf(1,i-1).lt.0)error stop 3
      tec=tec+0.5d0*(dble(outf(1,i-1))+dble(outf(1,i)))*1.d-12
    enddo
    id=id+1
    if(mode=='--short')then
      write(*,'(a,1x,i7,1x,*(es17.8,1x))')'VLEOIRI',id,outf(1:5,1),tec
    else if(mode=='--ne')then
      write(*,'(a,1x,i7,1x,es17.8)')'VLEOIRI',id,outf(1,1)
    else
      write(*,'(a,1x,i7,1x,*(es17.8,1x))')'VLEOIRI',id,outf(1:5,1),tec,outf(1,1:n)
    endif
    flush(6)
  enddo
end program

