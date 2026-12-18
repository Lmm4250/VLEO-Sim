! One active vehicle, serialized calls on KSP's physics thread.
integer(c_int) function vleo_wind(iyd,sec,alt,lat,lon,ap,out) bind(C,name="vleo_wind")
  use iso_c_binding
  use hwm14_module
  implicit none
  integer(c_int),value :: iyd
  real(c_double),value :: sec,alt,lat,lon,ap
  real(c_double),intent(out) :: out(2)
  real(4) :: w(2),aps(2)
  logical,save :: verified=.false.
  logical :: ok
  character(128) :: d
  character(16),parameter :: names(3)=[character(16) :: "hwm123114.bin","dwm07b104i.dat","gd2qd.dat"]
  integer(8),parameter :: expected(3)=[193608,4848,1500]
  integer(8) :: bytes
  integer :: i
  out=0
  vleo_wind=1
  if(abs(lat)>90.0d0 .or. alt < 0 .or. alt > 550) return
  if (.not.verified) then
    call get_environment_variable("HWMPATH",d)
    do i=1,3
      vleo_wind=10+i
      inquire(file=trim(names(i)),exist=ok,size=bytes)
      if(.not.ok) inquire(file=trim(d)//"/"//trim(names(i)),exist=ok,size=bytes)
      if(.not.ok .or. bytes/=expected(i)) return
    enddo
    verified=.true.
  endif
  aps=(/0.0,real(ap)/)
  call hwm14(iyd,real(sec),real(alt),real(lat),real(lon),0.0,0.0,0.0,aps,w)
  out=w
  vleo_wind=0
end function
